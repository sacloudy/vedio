import { useEffect, useState } from 'react'
import { Archive, CircleCheck, FileWarning, FolderOpen, HardDrive, Library, Plus, RefreshCw } from 'lucide-react'
import { management, rescan } from './api'
import type { Management } from './api'
import { bytes } from './format.ts'
import { CopyButton, Empty, Loading } from './ui'

export function Manage({ reload, revision }: { reload: () => Promise<void>; revision: number }) {
  const [data, setData] = useState<Management>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    setError('')
    management()
      .then(next => { if (active) setData(next) })
      .catch(e => { if (active) setError((e as Error).message) })
    return () => { active = false }
  }, [attempt, revision])

  if (error && !data) return <Empty error retry={() => setAttempt(n => n + 1)}>{error}</Empty>
  if (!data) return <Loading />

  const desktop = window.vedioDesktop
  const { root, total, size, missing, free, duplicates, archivedCount } = data

  async function scan() {
    setBusy(true); setNotice(''); setError('')
    try {
      const result = await rescan()
      const [fresh] = await Promise.all([management(), reload()])
      setData(fresh)
      setNotice(`扫描完成：新增 ${result.added} 部，更新 ${result.updated} 部，当前共 ${result.total} 部。`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <div className="manage">
    <div className="section-heading">
      <h1>视频库管理</h1>
      <div className="tool-row">
        {desktop && <button className="secondary" onClick={() => void desktop.choose()}><Plus size={15} />导入视频或课程包</button>}
        <button className="primary" disabled={busy} onClick={scan}>
          <RefreshCw className={busy ? 'spin' : ''} size={15} />
          {busy ? '正在扫描' : '重新扫描'}
        </button>
      </div>
    </div>

    <div className="source-path">
      <code>{root}</code>
      <CopyButton value={root} />
      {desktop && <button className="link" onClick={() => void desktop.reveal('')}><FolderOpen size={15} />在访达中显示</button>}
    </div>
    <p className="subtle">
      {desktop
        ? '可直接将视频或标准课程包拖进窗口导入，或放入库内 videos 目录后点击重新扫描。'
        : '将视频放入库内 videos 目录，或通过 vedio import / vedio publish 导入后重新扫描。'}
    </p>
    {error && <p role="alert" className="caution">{error}</p>}
    {notice && <p role="status" className="status"><CircleCheck size={15} />{notice}</p>}

    <div className="stats">
      {[
        { Icon: Library, title: '当前视频', value: total.toLocaleString() + ' 部' },
        { Icon: HardDrive, title: '原片总大小', value: bytes(size) },
        { Icon: HardDrive, title: '磁盘可用空间', value: bytes(free) },
        { Icon: Archive, title: '归档历史版', value: archivedCount + ' 部' },
      ].map(({ title, value, Icon }) => <div className="panel" key={title}>
        <div className="meta"><Icon size={16} />{title}</div><strong>{value}</strong>
      </div>)}
    </div>

    {missing > 0 && <section className="panel report">
      <div className="meta caution"><FileWarning size={16} />找不到原片 · {missing} 部</div>
      <p className="subtle">部分视频原件当前离线，请检查库内 videos 目录后点击「重新扫描」。</p>
    </section>}

    {!!duplicates?.length && <section className="panel report">
      <h2>文件内容重复 · {duplicates.length} 组</h2>
      <p className="subtle">同组文件共享相同 SHA-256，系统不会自动删除任何文件。</p>
      {duplicates.map(group => <details key={group[0]}>
        <summary>{group[0]} · {group.length} 处</summary>
        {group.map(name => <div className="source-path" key={name}>
          <code>{name}</code><CopyButton value={root + '/videos/' + name} />
        </div>)}
      </details>)}
    </section>}
  </div>
}
