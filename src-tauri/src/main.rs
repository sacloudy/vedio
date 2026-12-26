//! A single WKWebView, with a private stdio channel to the bundled Python sidecar.
use rfd::{FileDialog, MessageButtons, MessageDialog, MessageDialogResult};
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{ChildStdin, Command, Stdio},
    sync::{mpsc, Mutex},
    thread,
    time::{Duration, Instant},
};
use tauri::{
    ipc::CapabilityBuilder,
    menu::{CheckMenuItem, MenuBuilder, MenuItem, SubmenuBuilder},
    webview::NewWindowResponse,
    AppHandle, DragDropEvent, Manager, WebviewEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};

const HOTKEY: &str = "Command+Shift+K";
const SHOW: &str = "window.vedioDesktop.search()";
const VIDEO_EXTS: &[&str] = &[
    "mp4", "mov", "m4v", "mkv", "webm", "avi", "mpg", "mpeg", "ogv",
];
type Error = Box<dyn std::error::Error>;

struct Worker {
    writer: Mutex<ChildStdin>,
    start: Instant,
    port: u16,
}

impl Worker {
    fn send(&self, value: Value) -> Result<(), String> {
        let mut pipe = self.writer.lock().map_err(|_| "服务管道不可用")?;
        writeln!(pipe, "{value}").map_err(|_| "服务连接已断开，请重新启动 Vedio".into())
    }
}

fn emit(app: &AppHandle, event: &Value) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.eval(format!("window.vedioDesktop?.receive({event})"));
    }
}

fn receive(app: &AppHandle, event: Value) {
    if let Some(name) = event["confirm"].as_str() {
        let title = event["title"].as_str().unwrap_or(name);
        let target = if event["archived"].as_bool().unwrap_or(false) {
            "只移除这份历史版本，当前版本不受影响。"
        } else {
            "只移除视频库中的这份成片，库外原件不受影响。"
        };
        let accepted = MessageDialog::new()
            .set_title("删除视频并移到废纸篓？")
            .set_description(format!(
                "《{title}》\n文件名　{name}\n\n{target}保留笔记、观看进度和学习资料。"
            ))
            .set_buttons(MessageButtons::OkCancelCustom(
                "移到废纸篓".into(),
                "取消".into(),
            ))
            .show();
        if accepted == MessageDialogResult::Custom("移到废纸篓".into()) {
            let result = app
                .state::<Worker>()
                .send(json!({ "op": "trash", "id": event["id"], "stamp": event["stamp"] }));
            if let Err(message) = result {
                emit(app, &json!({ "message": message, "error": true }));
            }
        }
    } else {
        emit(app, &event);
    }
}

fn start_worker(app: &AppHandle, start: Instant) -> Result<u16, Error> {
    let service = app.path().resource_dir()?.join("service/vedio-service");
    let mut cmd = Command::new(service);
    let mut child = cmd
        .arg("--desktop")
        .env(
            "PATH",
            "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        )
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()?;
    let writer = child.stdin.take().ok_or("无法连接服务")?;
    let output = child.stdout.take().ok_or("无法读取服务状态")?;
    let handle = app.clone();
    let (tx, rx) = mpsc::sync_channel(1);
    thread::spawn(move || {
        // Only trust the port reported by our own child over its inherited pipe.
        let mut lines = BufReader::new(output).lines().map_while(Result::ok);
        if let Some(line) = lines.next() {
            let hello: Value = serde_json::from_str(&line).unwrap_or_default();
            if hello["pid"] == child.id() {
                let _ = tx.send(hello["port"].as_u64().and_then(|n| u16::try_from(n).ok()));
            }
        }
        drop(tx);
        for line in lines {
            if let Ok(value) = serde_json::from_str(&line) {
                receive(&handle, value);
            }
        }
        let _ = child.wait();
        if handle.get_webview_window("main").is_some() {
            emit(
                &handle,
                &json!({ "error": true, "message": "本地服务已停止，请重新打开 Vedio" }),
            );
        }
    });
    let port = rx
        .recv_timeout(Duration::from_secs(60))?
        .filter(|p| *p != 0)
        .ok_or("服务端口无效")?;
    app.manage(Worker {
        writer: Mutex::new(writer),
        start,
        port,
    });
    Ok(port)
}

fn import_paths(app: &AppHandle, paths: Vec<PathBuf>) {
    if paths.is_empty() {
        return;
    }
    if let Err(message) = app
        .state::<Worker>()
        .send(json!({ "op": "import", "paths": paths }))
    {
        emit(app, &json!({ "error": true, "message": message }));
    }
}

fn picker_import(app: AppHandle) {
    thread::spawn(move || {
        if let Some(files) = FileDialog::new()
            .set_title("导入视频或课程包")
            .add_filter("视频", VIDEO_EXTS)
            .pick_files_or_folders()
        {
            import_paths(&app, files);
        }
    });
}

fn picker_update(app: AppHandle, id: String) {
    thread::spawn(move || {
        if let Some(selected) = FileDialog::new()
            .set_title("选择新版本视频或课程包目录")
            .add_filter("视频与课程清单", &[
                "mp4", "mov", "m4v", "mkv", "webm", "avi", "mpg", "mpeg", "ogv", "json",
            ])
            .pick_file_or_folder()
        {
            if let Err(message) = app
                .state::<Worker>()
                .send(json!({ "op": "update", "id": id, "path": selected }))
            {
                emit(&app, &json!({ "error": true, "message": message }));
            }
        }
    });
}

#[cfg(feature = "smoke")]
fn smoke_enabled() -> bool {
    env::args().any(|s| s == "--smoke-test")
        && env::var_os("VEDIO_HOME")
            .is_some_and(|p| PathBuf::from(p).join(".smoke-library").is_file())
}

// No generic shell/filesystem bridge. Paths come only from the OS picker or native drop.
#[tauri::command]
fn desktop(app: AppHandle, action: String, id: String, detail: String) -> Result<(), String> {
    let worker = app.state::<Worker>();
    let valid = id.len() == 16 && id.bytes().all(|c| c.is_ascii_hexdigit());
    match action.as_str() {
        #[cfg(feature = "smoke")]
        "probe" if smoke_enabled() => {
            eprintln!("VEDIO_SMOKE {detail}");
            Ok(())
        }
        "ready" => {
            worker.send(json!({ "op": "ready" }))?;
            #[cfg(feature = "smoke")]
            if smoke_enabled() {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.eval(include_str!("smoke.js"));
                }
            }
            if env::args().any(|a| a == "--metrics") {
                eprintln!(
                    "VEDIO_READY ms={} port={} pid={}",
                    worker.start.elapsed().as_millis(),
                    worker.port,
                    std::process::id()
                );
            }
            Ok(())
        }
        "choose" => {
            picker_import(app.clone());
            Ok(())
        }
        "update" if valid => {
            picker_update(app.clone(), id);
            Ok(())
        }
        "reveal" if id.is_empty() || valid => worker.send(json!({ "op": "reveal", "id": id })),
        "trash" if valid => worker.send(json!({ "op": "confirm", "id": id })),
        "source" if valid && detail.len() < 8192 => {
            worker.send(json!({ "op": "source", "id": id, "link": detail }))
        }
        "resource" if valid => {
            let n: u32 = detail.parse().map_err(|_| "未知资料")?;
            worker.send(json!({ "op": "resource", "id": id, "index": n }))
        }
        _ => Err("无效的操作".into()),
    }
}

fn show_main(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = app.show();
        if w.is_minimized().unwrap_or(false) {
            let _ = w.unminimize();
        }
        let _ = w.show();
        let _ = w.set_focus();
        let _ = w.eval("window.vedioDesktop?.receive({closed:false})");
    }
}

fn focus(app: &AppHandle) {
    show_main(app);
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.eval(SHOW);
    }
}

fn setup_menu(app: &AppHandle) -> tauri::Result<()> {
    let about = SubmenuBuilder::new(app, "Vedio")
        .about_with_text("关于 Vedio", None)
        .separator()
        .hide_with_text("隐藏 Vedio")
        .hide_others_with_text("隐藏其他应用")
        .show_all_with_text("显示全部")
        .separator()
        .quit_with_text("退出 Vedio")
        .build()?;
    let choose = MenuItem::with_id(app, "choose", "导入视频或课程包…", true, Some("Cmd+O"))?;
    let reveal = MenuItem::with_id(app, "reveal", "在访达中显示", true, Some("Cmd+Shift+R"))?;
    let find = MenuItem::with_id(app, "find", "搜索视频、锚点、讲解和源码", true, Some("Cmd+K"))?;
    let toggle = CheckMenuItem::with_id(
        app,
        "hotkey",
        "全局搜索快捷键  ⇧⌘K",
        true,
        false,
        None::<&str>,
    )?;
    let flag = app.path().app_config_dir()?.join("global-search");
    if flag.is_file() && app.global_shortcut().register(HOTKEY).is_ok() {
        toggle.set_checked(true)?;
    }
    let file = SubmenuBuilder::new(app, "资料库")
        .item(&choose)
        .item(&reveal)
        .separator()
        .item(&find)
        .item(&toggle)
        .separator()
        .close_window_with_text("关闭窗口")
        .build()?;
    let edit = SubmenuBuilder::new(app, "编辑")
        .undo_with_text("撤销")
        .redo_with_text("重做")
        .separator()
        .cut_with_text("剪切")
        .copy_with_text("复制")
        .paste_with_text("粘贴")
        .select_all_with_text("全选")
        .build()?;
    let show = MenuItem::with_id(app, "show", "显示主窗口", true, Some("Cmd+0"))?;
    let window = SubmenuBuilder::new(app, "窗口")
        .item(&show)
        .separator()
        .minimize_with_text("最小化")
        .fullscreen_with_text("切换全屏")
        .build()?;
    app.set_menu(
        MenuBuilder::new(app)
            .items(&[&about, &file, &edit, &window])
            .build()?,
    )?;
    app.on_menu_event(move |app, event| match event.id().as_ref() {
        "show" => show_main(app),
        "choose" => {
            show_main(app);
            picker_import(app.clone());
        }
        "find" => focus(app),
        "reveal" => {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.eval("window.vedioDesktop.revealCurrent()");
            }
        }
        "hotkey" => {
            if toggle.is_checked().unwrap_or(false) {
                if app.global_shortcut().register(HOTKEY).is_err() {
                    let _ = toggle.set_checked(false);
                    emit(
                        app,
                        &json!({ "message": "快捷键已被占用，仍可在 Vedio 内按 ⌘K 搜索", "error": true }),
                    );
                } else if let Some(parent) = flag.parent() {
                    let _ = fs::create_dir_all(parent).and_then(|_| fs::write(&flag, "on"));
                }
            } else {
                let _ = app.global_shortcut().unregister(HOTKEY);
                let _ = fs::remove_file(&flag);
            }
        }
        _ => {}
    });
    Ok(())
}

fn run() -> Result<(), Error> {
    let start = Instant::now();
    tauri::Builder::default()
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _, event| {
                    if event.state == ShortcutState::Pressed {
                        focus(app);
                    }
                })
                .build(),
        )
        .invoke_handler(tauri::generate_handler![desktop])
        .setup(move |app| {
            let handle = app.handle().clone();
            let port = start_worker(&handle, start)?;
            if env::args().any(|a| a == "--metrics") {
                eprintln!(
                    "VEDIO_SERVICE ms={} pid={}",
                    start.elapsed().as_millis(),
                    std::process::id()
                );
            }
            let origin = format!("http://127.0.0.1:{port}");
            app.add_capability(
                CapabilityBuilder::new("worker")
                    .local(false)
                    .window("main")
                    .remote(format!("{origin}/*"))
                    .permission("local-actions")
                    .permission("core:window:allow-start-dragging")
                    .permission("core:window:allow-internal-toggle-maximize"),
            )?;
            setup_menu(&handle)?;
            // Bust any stale WKWebView HTTP cache left over from an older Vedio version on the same port.
            let url = format!(
                "{origin}/?v={}-{}",
                env!("CARGO_PKG_VERSION"),
                std::process::id()
            )
            .parse::<tauri::Url>()?;
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url.clone()))
                .title("Vedio")
                .title_bar_style(tauri::TitleBarStyle::Overlay)
                .hidden_title(true)
                .traffic_light_position(tauri::LogicalPosition::new(18., 28.))
                .inner_size(1240., 814.)
                .min_inner_size(800., 550.)
                .center()
                .initialization_script(include_str!("desktop.js"))
                .on_navigation(move |target| {
                    target.origin() == url.origin() && target.path() == "/"
                })
                .on_new_window(|target, _| {
                    if matches!(target.scheme(), "http" | "https") {
                        let _ = Command::new("/usr/bin/open").arg(target.as_str()).status();
                    }
                    NewWindowResponse::Deny
                })
                .build()?;
            let owner = handle.clone();
            window.on_webview_event(move |event| match event {
                WebviewEvent::DragDrop(DragDropEvent::Drop { paths, .. }) => {
                    emit(&owner, &json!({ "drag": false }));
                    import_paths(&owner, paths.clone())
                }
                WebviewEvent::DragDrop(DragDropEvent::Enter { .. }) => {
                    emit(&owner, &json!({ "drag": true }))
                }
                WebviewEvent::DragDrop(DragDropEvent::Leave) => {
                    emit(&owner, &json!({ "drag": false }))
                }
                _ => {}
            });
            window.on_window_event(move |event| {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    if let Some(w) = handle.get_webview_window("main") {
                        let _ = w.eval("window.vedioDesktop?.receive({closed:true})");
                        if w.is_fullscreen().unwrap_or(false) {
                            let _ = handle.hide();
                        } else {
                            let _ = w.hide();
                        }
                    }
                } else if matches!(event, WindowEvent::Focused(true)) {
                    emit(&handle, &json!({ "closed": false }));
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())?
        .run(|app, event| {
            if let tauri::RunEvent::Reopen { .. } = event {
                show_main(app);
            }
        });
    Ok(())
}

fn main() {
    if let Err(e) = run() {
        eprintln!("{e}");
        MessageDialog::new()
            .set_title("无法打开 Vedio")
            .set_description(format!(
                "无法启动本地视频库。请确认磁盘空间和片库访问权限。\n{e}"
            ))
            .show();
    }
}
