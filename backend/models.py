"""Strict Pydantic v2 data contracts for Layer 1 files, REST payloads, and course bundles."""
from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlsplit
import re

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

from .config import COURSE_ID_RE, ID_RE, OTHER_CATEGORY, DEFAULT_TOPIC, CODE_CATEGORY, SHA_RE, SLUG_RE


class VedioError(ValueError):
    """Domain error with an associated HTTP status code."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False)


MediaId = Annotated[str, StringConstraints(pattern=ID_RE.pattern)]
Sha256 = Annotated[str, StringConstraints(pattern=SHA_RE.pattern)]
Slug = Annotated[str, StringConstraints(pattern=SLUG_RE.pattern)]
CourseId = Annotated[str, StringConstraints(pattern=COURSE_ID_RE.pattern)]
SingleLine = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00\r\n]+$")]
TitleText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00\r\n]+$")]
TagText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[^\x00\r\n]+$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Paragraph = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1400)]
NodeId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9_-]{1,32}$")]

VideoKind = Literal["raw", "course"]
VideoRole = Literal["core", "elective", "archive"]
SearchKind = Literal["video", "anchor", "guide", "note", "subtitle", "source"]
VerificationBasis = Literal["snapshot", "manifest", "import"]


def _dedupe_list(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _https_url(value: str | None) -> str | None:
    if not value:
        return value
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or "@" in parts.netloc
        or re.search(r"[\s\\\x00-\x1f\x7f]", value)
        or not HttpUrl(value).host
    ):
        raise ValueError("仅接受不含凭据的 HTTPS 链接")
    for query in (parts.query, parts.fragment.split("?", 1)[-1]):
        for key, _ in parse_qsl(query, keep_blank_values=True):
            name = key.lower().replace("-", "").replace("_", "")
            if name.startswith(("xamz", "xoss", "xgoog")) or name in {
                "token", "accesstoken", "authtoken", "auth", "authkey", "apikey", "sig", "sign",
                "signature", "expires", "keypairid", "ossaccesskeyid", "wssecret", "jwt",
            }:
                raise ValueError("请移除链接中的临时签名或凭据参数")
    return value


HttpsUrl = Annotated[str, Field(max_length=2048), AfterValidator(_https_url)]


class Anchor(StrictModel):
    time: float = Field(ge=0)
    endTime: float | None = Field(default=None, ge=0)
    title: TitleText
    note: str = Field(default="", max_length=4000)
    concepts: list[TagText] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_bounds(self):
        if self.endTime is not None and self.endTime <= self.time:
            raise ValueError("锚点 endTime 必须大于 time")
        self.concepts = _dedupe_list(self.concepts)
        return self


class Concept(StrictModel):
    name: TagText
    time: float = Field(ge=0)


class Cue(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    path: str
    externalPath: str = ""
    line: int = Field(ge=1)
    endLine: int = Field(ge=1)
    symbol: str = ""
    sha256: str = ""
    snippet: str = ""
    firstLine: int = Field(default=1, ge=1)
    verificationBasis: VerificationBasis = "snapshot"


class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    file: str


class Repository(StrictModel):
    path: str
    commit: str = Field(default="", pattern=r"^([0-9a-f]{7,64})?$")


class VideoRecord(BaseModel):
    """Layer 1 on-disk single source of truth: metadata/<id>.json."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schemaVersion: int = Field(default=2, ge=2, le=2)
    id: MediaId
    sha256: Sha256
    file: str
    title: TitleText
    kind: VideoKind = "raw"
    category: SingleLine = OTHER_CATEGORY
    topic: SingleLine = DEFAULT_TOPIC
    tags: list[TagText] = Field(default_factory=list, max_length=40)
    role: VideoRole = "core"
    order: int = Field(default=999, ge=1, le=999)
    projects: list[TagText] = Field(default_factory=list, max_length=20)
    summary: str = Field(default="", max_length=8000)
    duration: float = Field(ge=0)
    size: int = Field(ge=0)
    width: int = Field(ge=0)
    height: int = Field(ge=0)
    codec: str = ""
    audio: bool = True
    created: str
    original: str = ""
    cover: str = ""
    anchors: list[Anchor] = Field(default_factory=list, max_length=1000)
    concepts: list[Concept] = Field(default_factory=list, max_length=1000)
    cues: list[Cue] = Field(default_factory=list)
    extraCues: list[Cue] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    guide: str = ""
    resources: list[Resource] = Field(default_factory=list)
    courseId: str = Field(default="", pattern=r"^$|^[a-z0-9][a-z0-9_-]{0,79}$")
    version: int = Field(default=0, ge=0)
    managedByVedio: bool = False
    repository: Repository | None = None
    autoCaption: str = ""
    trashRecord: str = ""
    archivedTrash: bool = False

    @model_validator(mode="after")
    def normalize_collections(self):
        self.tags = _dedupe_list(self.tags)
        self.projects = _dedupe_list(self.projects)
        if any(a.time >= b.time for a, b in zip(self.anchors, self.anchors[1:])):
            raise ValueError("锚点 time 必须严格递增")
        seen_concepts: set[tuple[str, float]] = set()
        unique_concepts: list[Concept] = []
        for c in self.concepts:
            key = (c.name, c.time)
            if key not in seen_concepts:
                seen_concepts.add(key)
                unique_concepts.append(c)
        self.concepts = unique_concepts
        return self


# --- Layer 1 Topic Schema (metadata/topics.json) ---


class Stage(StrictModel):
    title: ShortText
    summary: str = Field(default="", max_length=500)
    videos: list[MediaId] = Field(default_factory=list, max_length=40)


class Bridge(StrictModel):
    label: str = Field(default="", max_length=60)
    takeaway: str = Field(default="", max_length=500)
    nextPrompt: str = Field(default="", max_length=400)


class GlossaryItem(StrictModel):
    term: ShortText
    meaning: Paragraph


class ArchNode(StrictModel):
    id: NodeId
    label: ShortText
    role: str = Field(default="", max_length=120)
    x: int = Field(ge=0, le=1200)
    y: int = Field(ge=0, le=520)
    w: int = Field(default=156, ge=80, le=260)
    h: int = Field(default=54, ge=36, le=120)
    videos: list[MediaId] = Field(default_factory=list, max_length=40)


class ArchEdge(StrictModel):
    source: NodeId
    target: NodeId
    label: str = Field(default="", max_length=60)


class Architecture(StrictModel):
    caption: str = Field(default="", max_length=400)
    width: int = Field(default=760, ge=360, le=1200)
    height: int = Field(default=240, ge=140, le=520)
    nodes: list[ArchNode] = Field(default_factory=list, max_length=16)
    edges: list[ArchEdge] = Field(default_factory=list, max_length=28)


class Capstone(StrictModel):
    checklist: list[Paragraph] = Field(default_factory=list, max_length=12)
    scenario: Paragraph | None = None
    hint: str = Field(default="", max_length=1400)


class Reference(StrictModel):
    title: Paragraph
    text: Paragraph
    url: HttpsUrl | None = None


class TopicRecord(StrictModel):
    slug: Slug
    category: SingleLine
    name: SingleLine
    summary: str = Field(default="", max_length=4000)
    order: int = Field(default=999, ge=1, le=999)
    stages: list[Stage] = Field(default_factory=list, max_length=12)
    bridges: dict[MediaId, Bridge] = Field(default_factory=dict)
    architecture: Architecture | None = None
    glossary: list[GlossaryItem] = Field(default_factory=list, max_length=30)
    capstone: Capstone | None = None
    references: list[Reference] = Field(default_factory=list, max_length=20)


class TopicsFile(StrictModel):
    schemaVersion: int = Field(default=1, ge=1, le=1)
    topics: list[TopicRecord] = Field(default_factory=list)


# --- REST API Payloads ---


class StatePatch(StrictModel):
    progress: float | None = Field(default=None, ge=0)
    favorite: bool | None = None
    notes: str | None = Field(default=None, max_length=100_000)


class MetaPatch(StrictModel):
    title: TitleText | None = None
    kind: VideoKind | None = None
    category: SingleLine | None = None
    topic: SingleLine | None = None
    tags: list[TagText] | None = Field(default=None, max_length=40)
    role: VideoRole | None = None
    order: int | None = Field(default=None, ge=1, le=999)
    projects: list[TagText] | None = Field(default=None, max_length=20)
    summary: str | None = Field(default=None, max_length=8000)


class AnchorsPut(StrictModel):
    anchors: list[Anchor] = Field(max_length=1000)


class GuidePut(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    content: str = Field(max_length=500_000)


class TopicCreate(StrictModel):
    slug: Slug | None = None
    category: SingleLine
    name: SingleLine
    summary: str = Field(default="", max_length=4000)
    order: int = Field(default=999, ge=1, le=999)
    stages: list[Stage] = Field(default_factory=list, max_length=12)
    bridges: dict[MediaId, Bridge] = Field(default_factory=dict)
    architecture: Architecture | None = None
    glossary: list[GlossaryItem] = Field(default_factory=list, max_length=30)
    capstone: Capstone | None = None
    references: list[Reference] = Field(default_factory=list, max_length=20)


class TopicPatch(StrictModel):
    category: SingleLine | None = None
    name: SingleLine | None = None
    summary: str | None = Field(default=None, max_length=4000)
    order: int | None = Field(default=None, ge=1, le=999)
    stages: list[Stage] | None = Field(default=None, max_length=12)
    bridges: dict[MediaId, Bridge] | None = None
    architecture: Architecture | None = None
    glossary: list[GlossaryItem] | None = Field(default=None, max_length=30)
    capstone: Capstone | None = None
    references: list[Reference] | None = Field(default=None, max_length=20)


class VersionPair(StrictModel):
    previous: MediaId
    next: MediaId


class VersionLink(VersionPair):
    change: str = Field(default="", max_length=4000)


# --- Standard Course Bundle Manifest (course.json) ---


class CourseManifest(StrictModel):
    schemaVersion: int = Field(default=1, ge=1, le=1)
    courseId: CourseId
    version: int = Field(default=1, ge=1)
    title: TitleText
    video: str = Field(min_length=1, max_length=500)
    sha256: str = Field(default="", pattern=r"^$|^[a-f0-9]{64}$")
    kind: VideoKind = "course"
    category: SingleLine = CODE_CATEGORY
    topic: SingleLine = "源码课程"
    tags: list[TagText] = Field(default_factory=list, max_length=40)
    role: VideoRole = "core"
    order: int = Field(default=999, ge=1, le=999)
    projects: list[TagText] = Field(default_factory=list, max_length=20)
    summary: str = Field(default="", max_length=8000)
    anchors: list[Anchor] = Field(default_factory=list, max_length=1000)
    concepts: list[Concept] = Field(default_factory=list, max_length=1000)
    guide: str | None = None
    subtitles: dict[str, str] = Field(default_factory=dict)
    sourceMap: str | None = None
    sourceRoot: str | None = None
    repository: Repository | None = None
    experiments: str | None = None
    screenshots: str | None = None
    qa: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_bundle(self):
        if self.qa.get("passed") is not True:
            raise ValueError("课程清单必须包含 qa.passed = true")
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", k) for k in self.subtitles):
            raise ValueError("字幕语言标识非法")
        if any(a.time >= b.time for a, b in zip(self.anchors, self.anchors[1:])):
            raise ValueError("课程锚点 time 必须严格递增")
        return self
