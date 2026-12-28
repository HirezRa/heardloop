"""Request/response models. Input is validated here; nothing else trusts raw request data."""

import re
import uuid
from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from heardloop.ai_assist import AssistAction, AssistTone
from heardloop.models import CampaignStatus, WorkspaceRole
from heardloop.security.passwords import MAX_LENGTH

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}$")


_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_CONTROL_CHARS_KEEP_NEWLINE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")


def _reject_controls(s: str, *, allow_newline: bool = False) -> str:
    """C0/C1 control characters have no place in names or notes (log and header injection, invisible text).

    Multi-line fields may contain a plain line feed; a carriage return is still refused.
    """
    pattern = _CONTROL_CHARS_KEEP_NEWLINE if allow_newline else _CONTROL_CHARS
    if pattern.search(s):
        raise ValueError("must not contain control characters")
    return s


def _email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 320 or not _EMAIL.match(value):
        raise ValueError("invalid e-mail address")
    return value


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class WebhookIn(Strict):
    """Outgoing webhook URL. Query strings may carry tokens — export strips them separately."""

    url: str = Field(min_length=1, max_length=2048)
    include_text: bool = False

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        v = v.strip()
        u = urlparse(v)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("url must start with http:// or https:// and include a host")
        if u.username or u.password:
            raise ValueError("url must not contain a user name or password; use the signing secret")
        if any(c.isspace() for c in v):
            raise ValueError("url must not contain spaces")
        return v


class LoginRequest(Strict):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=MAX_LENGTH)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return _email(v)


class ChangePasswordRequest(Strict):
    current_password: str = Field(min_length=1, max_length=MAX_LENGTH)
    new_password: str = Field(min_length=1, max_length=MAX_LENGTH)


class MembershipOut(BaseModel):
    workspace_id: uuid.UUID
    workspace_name: str
    role: WorkspaceRole


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str
    locale: str


_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class UiPrefs(Strict):
    """Interface preferences, per user. Everything here is cosmetic; secrets and server settings stay in .env.

    `locale` null = the server default (UI_LANGUAGE). Unknown values are rejected, not guessed.
    `dismissed_update` is the latest version the user dismissed on the update banner (e.g. "0.9.1").
    """

    locale: Literal["en", "he"] | None = None
    date_format: Literal["dmy", "mdy", "ymd"] = "dmy"
    time_format: Literal["24h", "12h"] = "24h"
    font_size: Literal["s", "m", "l", "xl"] = "m"
    theme: Literal["system", "light", "dark"] = "system"
    accent: str = "#0a66c2"
    dismissed_update: str | None = None
    # Last workspace the user chose in the switcher; ignored when they left that workspace.
    workspace_id: uuid.UUID | None = None
    # Workspaces where the voice-profile wizard prompt was already shown (#84): it appears once each.
    voice_wizard_seen: list[uuid.UUID] = Field(default_factory=list, max_length=50)

    @field_validator("accent")
    @classmethod
    def _check_accent(cls, v: str) -> str:
        if not _HEX_COLOR.match(v):
            raise ValueError("accent must look like #1a2b3c")
        return v.lower()

    @field_validator("dismissed_update")
    @classmethod
    def _check_dismissed(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        if not re.fullmatch(r"\d+\.\d+\.\d+", v):
            raise ValueError("dismissed_update must look like 1.2.3")
        return v


class SessionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip_address: str | None
    user_agent: str | None
    current: bool


class SessionsRevokedOut(BaseModel):
    revoked: int


class MeOut(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    csrf_token: str
    mfa_enabled: bool
    ui_prefs: UiPrefs
    ai_assist: bool = False  # the owner configured AI_BASE_URL / AI_MODEL; the editor shows the assistant
    ai_host: str | None = None  # where assistant requests go (host[:port]); shown next to the assistant


class MfaChallenge(BaseModel):
    """Login step 1 passed; the client must POST the code to /auth/mfa/verify."""

    mfa_required: bool = True
    csrf_token: str


class MfaCodeRequest(Strict):
    code: str = Field(min_length=6, max_length=32)  # 6-digit TOTP or a recovery code (xxxx-xxxx-xxxx-xxxx)


class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class MfaPasswordRequest(Strict):
    password: str = Field(min_length=1, max_length=MAX_LENGTH)


class MfaDisableRequest(Strict):
    password: str = Field(min_length=1, max_length=MAX_LENGTH)
    code: str = Field(min_length=6, max_length=32)


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    role: WorkspaceRole


class AddMemberRequest(Strict):
    email: str = Field(max_length=320)
    display_name: str = Field(min_length=1, max_length=200)
    role: WorkspaceRole
    # Used only when the e-mail has no account yet. The new user should change it after first login.
    initial_password: str | None = Field(default=None, max_length=MAX_LENGTH)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return _email(v)

    @field_validator("display_name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        v = _reject_controls(v).strip()
        if not v:
            raise ValueError("display_name is required")
        return v


class UpdateMemberRequest(Strict):
    role: WorkspaceRole


class SessionInfo(BaseModel):
    expires_at: datetime


class WorkspaceSettingsOut(BaseModel):
    workspace_id: uuid.UUID
    name: str
    time_zone: str
    require_approval: bool
    weekly_digest: bool
    can_edit: bool


class BackupStatusOut(BaseModel):
    """Newest backup, from the backup service's manifest. Status and sizes only: no file names or paths.

    `configured` is false when there is no manifest (no backup has run yet, or the status path is empty).
    `status` is `ok`, `failed`, or `unreadable` (a manifest exists but cannot be understood).
    `stale` is true when the last good backup is 36 hours old or more.
    """

    configured: bool
    status: Literal["ok", "failed", "unreadable"] | None = None
    stale: bool = False
    finished_at: datetime | None = None
    age_hours: float | None = None
    db_bytes: int = 0
    media_bytes: int = 0
    encrypted: bool = False
    error: str | None = None


class WorkspaceSettingsUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    time_zone: str | None = Field(default=None, min_length=1, max_length=64)
    require_approval: bool | None = None
    weekly_digest: bool | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = _reject_controls(v).strip()
        if not v:
            raise ValueError("name must not be empty")
        return v

    @field_validator("time_zone")
    @classmethod
    def _check_tz(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if v not in _time_zones():
            raise ValueError("unknown time zone")
        return v


def _time_zones() -> frozenset[str]:
    from heardloop.timeutil import available_time_zones

    return available_time_zones()


# ---- Audiences (FR-28) ----

_AUDIENCE_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,15}$")
WEEKEND_MAX_DAYS = 3


def _check_weekend(v: list[int] | None) -> list[int] | None:
    if v is None:
        return None
    days = sorted(set(v))
    if any(d < 0 or d > 6 for d in days):
        raise ValueError("weekend_days: 0 (Monday) to 6 (Sunday)")
    if len(days) > WEEKEND_MAX_DAYS:
        raise ValueError(f"weekend_days: at most {WEEKEND_MAX_DAYS} days")
    return days


class _AudienceFields(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    code: str | None = Field(default=None, min_length=1, max_length=16)
    time_zone: str | None = Field(default=None, min_length=1, max_length=64)
    weekend_days: list[int] | None = Field(default=None, max_length=7)
    is_default: bool | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = _reject_controls(v).strip()
        if not v:
            raise ValueError("name must not be empty")
        return v

    @field_validator("code")
    @classmethod
    def _check_code(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip().upper()
        if not _AUDIENCE_CODE.match(v):
            raise ValueError("code: letters, digits, '_' or '-', up to 16 characters")
        return v

    @field_validator("time_zone")
    @classmethod
    def _check_tz(cls, v: str | None) -> str | None:
        if v is not None and v not in _time_zones():
            raise ValueError("unknown time zone")
        return v

    @field_validator("weekend_days")
    @classmethod
    def _check_days(cls, v: list[int] | None) -> list[int] | None:
        return _check_weekend(v)


class AudienceCreate(_AudienceFields):
    name: str = Field(min_length=1, max_length=80)
    code: str = Field(min_length=1, max_length=16)
    time_zone: str = Field(min_length=1, max_length=64)
    weekend_days: list[int] = Field(default_factory=lambda: [5, 6], max_length=7)
    is_default: bool = False


class AudienceUpdate(_AudienceFields):
    """Only the fields that are sent change. `is_default: true` moves the default to this audience."""


class AudiencePreset(BaseModel):
    code: str
    name: str
    time_zone: str
    weekend_days: list[int]


class AudienceOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    time_zone: str
    weekend_days: list[int]  # 0 = Monday ... 6 = Sunday
    is_default: bool
    position: int
    post_count: int  # posts with this audience set directly (campaign inheritance not counted)
    created_at: datetime


class AuditEntryOut(BaseModel):
    id: int
    at: datetime
    action: str
    entity: str
    entity_id: str | None
    actor_id: uuid.UUID | None
    actor_name: str | None
    ip_address: str | None
    changes: dict[str, object] | None


class AuditPurgeRequest(Strict):
    """Owner clears the workspace's activity log, all of it or only entries before a date."""

    password: str = Field(min_length=1, max_length=MAX_LENGTH)
    before: datetime | None = None  # null = everything

    @field_validator("before")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and (v.tzinfo is None or v.utcoffset() is None):
            raise ValueError("before must include a time zone offset")
        return v


class AuditPurgeOut(BaseModel):
    deleted: int


class AuditPage(BaseModel):
    items: list[AuditEntryOut]
    next_before_id: int | None


# ---- Posts ----

POST_MAX_CHARS = 3000  # LinkedIn commentary limit


def _post_body(v: str) -> str:
    if not v.strip():
        raise ValueError("body must not be empty")
    if len(v) > POST_MAX_CHARS:
        raise ValueError(f"body must be at most {POST_MAX_CHARS} characters")
    return v


class LinkCard(Strict):
    """A LinkedIn 'article' attachment. The post's image, if any, becomes the card thumbnail."""

    url: str = Field(min_length=1, max_length=2048)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=300)

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        from heardloop.linkpreview import LinkPreviewError, validate_url

        try:
            return validate_url(v)
        except LinkPreviewError as exc:
            raise ValueError("url must be a full http(s) address without credentials") from exc

    @field_validator("title", "description")
    @classmethod
    def _one_line(cls, v: str | None, info: ValidationInfo) -> str | None:
        cleaned = " ".join(v.split()) if v else v
        if info.field_name == "title" and not cleaned:
            raise ValueError("title is required")
        return cleaned or None


class PostCreate(Strict):
    # Required for drafts; optional for ideas until promote (prompt 56).
    account_id: uuid.UUID | None = None
    body: str = Field(max_length=POST_MAX_CHARS)
    campaign_id: uuid.UUID | None = None
    audience_id: uuid.UUID | None = None  # the market this post targets; empty = the campaign's, else none
    media_ids: list[uuid.UUID] = Field(default_factory=list, max_length=1)  # one image per post for now
    link: LinkCard | None = None
    as_idea: bool = False  # #86: create as idea (cannot schedule until promoted)
    idea_topic: str | None = Field(default=None, max_length=80)
    idea_format: str | None = Field(default=None, max_length=64)

    @field_validator("body")
    @classmethod
    def _check_body(cls, v: str) -> str:
        return _post_body(v)

    @field_validator("idea_topic", "idea_format")
    @classmethod
    def _strip_idea(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _account_when_not_idea(self) -> "PostCreate":
        if not self.as_idea and self.account_id is None:
            raise ValueError("account_id is required")
        return self


class PromoteIdeaRequest(Strict):
    """Optional account when the idea has none yet (prompt 56)."""

    account_id: uuid.UUID | None = None


class PostUpdate(Strict):
    body: str | None = Field(default=None, max_length=POST_MAX_CHARS)
    account_id: uuid.UUID | None = None
    # Send `"campaign_id": null` to remove the post from its campaign; leave the field out to keep it.
    campaign_id: uuid.UUID | None = None
    # Same rule for the audience (planning metadata: no new review, allowed on published posts).
    audience_id: uuid.UUID | None = None
    # Same rule: null removes the link card, leaving it out keeps the current one.
    link: LinkCard | None = None
    media_ids: list[uuid.UUID] | None = Field(default=None, max_length=1)  # [] removes the image
    idea_topic: str | None = Field(default=None, max_length=80)
    idea_format: str | None = Field(default=None, max_length=64)

    # `body` may be empty here (max length is enforced by the field): empty text is valid only for posts
    # created by an import, and `update_post` answers `body_required` for every other post.

    @field_validator("idea_topic", "idea_format")
    @classmethod
    def _strip_idea(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class ScheduleRequest(Strict):
    """Either an absolute time with offset, or a wall-clock time in the workspace time zone."""

    scheduled_at: datetime | None = None
    local_time: datetime | None = None  # e.g. 2026-10-16T08:00, interpreted in the workspace time zone

    @field_validator("scheduled_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and (v.tzinfo is None or v.utcoffset() is None):
            raise ValueError("scheduled_at must include a time zone offset")
        return v

    @field_validator("local_time")
    @classmethod
    def _naive(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is not None:
            raise ValueError("local_time must not include an offset")
        return v


class RejectRequest(Strict):
    comment: str = Field(min_length=1, max_length=2000)

    @field_validator("comment")
    @classmethod
    def _plain(cls, v: str) -> str:
        return _reject_controls(v, allow_newline=True)


class MediaRef(BaseModel):
    id: uuid.UUID
    url: str
    mime_type: str | None = None


# Letters/digits/underscore plus Hebrew points and generic combining marks (the editor uses \p{M}).
_HASHTAG_WORD = re.compile(r"^[^\W_][\w\u0591-\u05C7\u0300-\u036F]{0,63}$", re.UNICODE)


class HashtagIn(Strict):
    tag: str = Field(min_length=1, max_length=65)

    @field_validator("tag")
    @classmethod
    def _check_tag(cls, v: str) -> str:
        v = _reject_controls(v).strip().lstrip("#").strip()
        if not _HASHTAG_WORD.match(v):
            raise ValueError("a hashtag is one word: letters, digits or '_', up to 64 characters")
        return v


class HashtagsOut(BaseModel):
    saved: list[str]
    recent: list[str]
    recommended_max: int = 5


class LinkPreviewRequest(Strict):
    url: str = Field(min_length=1, max_length=2048)


class AssistRequest(Strict):
    action: AssistAction
    text: str = Field(min_length=1, max_length=POST_MAX_CHARS)
    tone: AssistTone | None = None


class AssistOut(BaseModel):
    text: str | None  # rewritten text (all actions except hashtags)
    hashtags: list[str]  # hashtags action only, without "#"
    warnings: list[str] = Field(default_factory=list)
    foreign_words: list[str] = Field(default_factory=list)


class DraftQuestionsRequest(Strict):
    """Ask before write (#83): the idea the AI asks about. Nothing is stored."""

    idea: str = Field(min_length=1, max_length=POST_MAX_CHARS)

    @field_validator("idea")
    @classmethod
    def _idea_text(cls, v: str) -> str:
        return _reject_controls(v, allow_newline=True)


class DraftQuestionsOut(BaseModel):
    questions: list[str]


class DraftAnswer(Strict):
    question: str = Field(min_length=1, max_length=300)
    answer: str = Field(default="", max_length=2_000)

    @field_validator("question", "answer")
    @classmethod
    def _answer_text(cls, v: str) -> str:
        return _reject_controls(v, allow_newline=True)


class DraftFromIdeaRequest(Strict):
    idea: str = Field(min_length=1, max_length=POST_MAX_CHARS)
    answers: list[DraftAnswer] = Field(default_factory=list, max_length=3)
    tone: AssistTone | None = None

    @field_validator("idea")
    @classmethod
    def _idea_text(cls, v: str) -> str:
        return _reject_controls(v, allow_newline=True)


HookTrait = Literal["question", "number", "first_person", "short", "line_break", "emoji"]


class HookOut(BaseModel):
    """One published opening (#85) with the latest measurement of its post."""

    post_id: uuid.UUID
    hook: str
    traits: list[HookTrait]
    published_at: datetime | None
    impressions: int | None
    engagement_rate: float | None  # engagement / impressions


class HookLibraryOut(BaseModel):
    hooks: list[HookOut]
    total: int  # published posts with a non-empty opening
    measured: int  # of those, with impressions


class HookSuggestRequest(Strict):
    text: str = Field(min_length=1, max_length=POST_MAX_CHARS)

    @field_validator("text")
    @classmethod
    def _post_text(cls, v: str) -> str:
        return _reject_controls(v, allow_newline=True)


class HookSuggestionOut(BaseModel):
    text: str
    foreign_words: list[str]
    similar: HookOut | None  # the closest past opening with a measurement


class HookSuggestOut(BaseModel):
    suggestions: list[HookSuggestionOut]


class VoiceWizardAnswers(Strict):
    """Onboarding questionnaire (#84). Every answer is optional."""

    audience: str = Field(default="", max_length=1_000)
    goal: str = Field(default="", max_length=1_000)
    tone: str = Field(default="", max_length=1_000)
    topics: str = Field(default="", max_length=1_000)
    avoid: str = Field(default="", max_length=1_000)
    story: str = Field(default="", max_length=1_000)

    @field_validator("*")
    @classmethod
    def _answer_text(cls, v: str) -> str:
        return _reject_controls(v, allow_newline=True)


class VoiceWizardRequest(Strict):
    answers: VoiceWizardAnswers = Field(default_factory=VoiceWizardAnswers)
    samples: list[str] = Field(default_factory=list, max_length=3)
    use_ai: bool = True

    @field_validator("samples")
    @classmethod
    def _samples(cls, items: list[str]) -> list[str]:
        out: list[str] = []
        for raw in items:
            s = _reject_controls(raw, allow_newline=True)
            if len(s) > POST_MAX_CHARS:
                raise ValueError("sample too long")
            out.append(s)
        return out


class VoiceWizardDraftOut(BaseModel):
    voice: str
    audience: str
    topics: list[str]
    never_say: list[str]
    story_bank: list[str]
    source: Literal["ai", "answers"]
    warnings: list[str] = Field(default_factory=list)
    foreign_words: list[str] = Field(default_factory=list)


class StoryBankAdd(Strict):
    item: str = Field(min_length=1, max_length=2_000)

    @field_validator("item")
    @classmethod
    def _item_text(cls, v: str) -> str:
        v = _reject_controls(v, allow_newline=True).strip()
        if not v:
            raise ValueError("empty")
        return v


class RepurposeRequest(Strict):
    """Create a new draft from a published post (#87). `copy` needs no AI; other modes use assist."""

    mode: Literal["copy", "shorten", "translate_en", "translate_he", "reformat"] = "copy"


class LinkPreviewOut(BaseModel):
    url: str
    title: str | None
    description: str | None
    image_url: str | None
    site_name: str | None


class PostOut(BaseModel):
    id: uuid.UUID
    status: str
    account_id: uuid.UUID | None
    account_name: str
    account_needs_reconnect_reason: str | None = None
    campaign_id: uuid.UUID | None
    audience_id: uuid.UUID | None = None  # set on the post itself
    effective_audience_id: uuid.UUID | None = None  # the post's, else its campaign's
    body: str
    media: list[MediaRef]
    link: LinkCard | None
    version_count: int
    scheduled_at: datetime | None
    published_at: datetime | None
    linkedin_post_urn: str | None
    linkedin_url: str | None
    external_source: str | None = None  # "linkedin_export" for posts created by an analytics import
    idea_topic: str | None = None
    idea_format: str | None = None
    last_error: str | None
    last_review_comment: str | None
    created_at: datetime
    updated_at: datetime


class PostCountsOut(BaseModel):
    """Posts per status for the list filters; every status is present."""

    counts: dict[str, int]
    total: int


class RepurposeOut(BaseModel):
    post: PostOut
    warnings: list[str] = Field(default_factory=list)
    foreign_words: list[str] = Field(default_factory=list)


class PostVersionOut(BaseModel):
    """One historical save of a post. At most 200 newest are listed; older rows stay in the database."""

    id: uuid.UUID
    created_at: datetime
    author_id: uuid.UUID
    author_name: str
    body: str
    media_ids: list[uuid.UUID]
    link: LinkCard | None
    is_current: bool
    approved: bool


class RestoreOut(PostOut):
    warnings: list[str] = Field(default_factory=list)


# ---- Campaigns (FR-06, FR-07) ----

_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_TAG = re.compile(r"^[\w-]{1,64}$")


def _clean_tags(v: list[str] | None) -> list[str] | None:
    if v is None:
        return None
    out: list[str] = []
    for tag in v:
        tag = tag.strip().lstrip("#")
        if not _TAG.match(tag):
            raise ValueError("tags: letters, digits, '_' or '-', up to 64 characters")
        if tag.lower() not in (t.lower() for t in out):
            out.append(tag)
    return out


class _CampaignFields(Strict):
    goal: str | None = Field(default=None, max_length=1000)
    audience: str | None = Field(default=None, max_length=1000)
    audience_id: uuid.UUID | None = (
        None  # the market; posts of the campaign inherit it unless they set their own
    )
    start_date: date | None = None
    end_date: date | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    color: str | None = None

    @field_validator("goal", "audience")
    @classmethod
    def _check_text(cls, v: str | None) -> str | None:
        return None if v is None else _reject_controls(v, allow_newline=True)

    @field_validator("color")
    @classmethod
    def _check_color(cls, v: str | None) -> str | None:
        if v is not None and not _COLOR.match(v):
            raise ValueError("color must look like #1a2b3c")
        return v.lower() if v else v

    @field_validator("tags")
    @classmethod
    def _check_tags(cls, v: list[str] | None) -> list[str] | None:
        return _clean_tags(v)


class CampaignCreate(_CampaignFields):
    name: str = Field(min_length=1, max_length=200)
    status: CampaignStatus = CampaignStatus.PLANNED

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        if not _reject_controls(v).strip():
            raise ValueError("name must not be empty")
        return v.strip()


class CampaignUpdate(_CampaignFields):
    """Only the fields that are sent change. Send null for goal/audience/dates to clear them."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: CampaignStatus | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str | None) -> str | None:
        if v is not None and not _reject_controls(v).strip():
            raise ValueError("name must not be empty")
        return v.strip() if v else v


class CampaignOut(BaseModel):
    id: uuid.UUID
    name: str
    goal: str | None
    audience: str | None
    audience_id: uuid.UUID | None = None
    start_date: date | None
    end_date: date | None
    tags: list[str]
    color: str
    status: str
    post_counts: dict[str, int]  # status -> number of posts
    created_at: datetime


# ---- Calendar (FR-16) ----


class CalendarItem(BaseModel):
    post_id: uuid.UUID
    status: str
    at: datetime  # scheduled time, or publish time for published posts (UTC)
    local_time: str  # same moment as wall-clock time in the workspace time zone, e.g. 2026-10-16T08:00
    snippet: str
    account_name: str
    campaign_id: uuid.UUID | None
    campaign_name: str | None
    color: str | None
    can_reschedule: bool


class StreakOut(BaseModel):
    """Posting streak (#88): consecutive ISO weeks with a published post."""

    streak_weeks: int
    weeks: list[str]  # e.g. ["2026-W40", ...] recent active weeks
    suggested_format: str  # lesson | story | checklist | question | tip | opinion


class CalendarOut(BaseModel):
    time_zone: str
    start: date
    end: date
    items: list[CalendarItem]
    truncated: bool = False  # more than MAX_ITEMS posts in the range
    streak: StreakOut | None = None


# ---- Metrics and reports (FR-21 to FR-28) ----

METRIC_FIELDS = ("impressions", "reactions", "comments", "reposts", "clicks", "saves", "followers")


class MetricsIn(Strict):
    """A measurement of a published post as read on LinkedIn. Unknown numbers are simply left out."""

    captured_at: datetime | None = None  # default: now
    impressions: int | None = Field(default=None, ge=0, le=10**12)
    reactions: int | None = Field(default=None, ge=0, le=10**12)
    comments: int | None = Field(default=None, ge=0, le=10**12)
    reposts: int | None = Field(default=None, ge=0, le=10**12)
    clicks: int | None = Field(default=None, ge=0, le=10**12)
    saves: int | None = Field(default=None, ge=0, le=10**12)
    followers: int | None = Field(default=None, ge=0, le=10**12)
    note: str | None = Field(default=None, max_length=200)

    @field_validator("note")
    @classmethod
    def _check_note(cls, v: str | None) -> str | None:
        return None if v is None else _reject_controls(v, allow_newline=True)

    @field_validator("captured_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        if v is not None and (v.tzinfo is None or v.utcoffset() is None):
            raise ValueError("captured_at must include a time zone offset")
        return v


class DemographicOut(BaseModel):
    category: str
    value: str
    share: float  # 0-1


class TopFieldsOut(BaseModel):
    job_title: str | None = None
    location: str | None = None
    industry: str | None = None


class MetricsOut(BaseModel):
    id: uuid.UUID
    captured_at: datetime
    impressions: int | None
    reactions: int | None
    comments: int | None
    reposts: int | None
    clicks: int | None
    saves: int | None
    followers: int | None
    # Only filled by LinkedIn exports.
    members_reached: int | None = None
    profile_viewers: int | None = None
    followers_gained: int | None = None
    sends: int | None = None
    demographics: list[DemographicOut] | None = None
    top: TopFieldsOut | None = None
    note: str | None
    source: str
    recorded_by_name: str | None


class ImportResultOut(MetricsOut):
    """Result of importing one LinkedIn export: the stored measurement plus the post it belongs to."""

    post_id: uuid.UUID
    created: bool  # true when the post itself was created by the import


class ReportPost(BaseModel):
    post_id: uuid.UUID
    published_at: datetime
    snippet: str
    campaign_id: uuid.UUID | None
    campaign_name: str | None
    audience_id: uuid.UUID | None = None  # the post's, else its campaign's
    audience_code: str | None = None
    time_zone: str = "UTC"  # the audience's zone (workspace zone without an audience)
    local_weekday: int = 0  # 0 = Monday, in `time_zone`
    local_hour: int = 0  # 0-23, in `time_zone`
    weekend: bool = False  # published on the audience's weekend
    media_kind: str  # none | image | video | link
    impressions: int | None
    reactions: int | None
    comments: int | None
    reposts: int | None
    clicks: int | None
    saves: int | None
    members_reached: int | None = None  # from LinkedIn exports
    followers_gained: int | None = None  # from LinkedIn exports
    engagement: int  # reactions + comments + reposts + saves (known values)
    engagement_rate: float | None  # engagement / impressions
    measured_at: datetime | None
    measured_age_days: float | None = None  # measured_at - published_at, in days (one decimal)
    off_window: bool = False  # old enough, but the measurement is far from the requested window
    preliminary: bool = False  # the post is younger than the window: its numbers will still grow


class ReportBucket(BaseModel):
    key: str  # a date, a campaign name, a weekday number, an hour, a media kind
    label: str | None = None
    posts: int
    measured: int
    impressions: int
    engagement: int
    members_reached: int = 0  # sum of the latest measurements that have it (exports only)
    followers_gained: int = 0
    avg_impressions: float | None
    avg_engagement_rate: float | None
    weekend: bool | None = None  # weekday buckets only: a weekend day for the audience shown


class WhatWorkedPost(BaseModel):
    post_id: uuid.UUID
    published_at: datetime
    snippet: str
    impressions: int
    engagement_rate: float
    media_kind: str


class WhatWorkedLine(BaseModel):
    """One pattern worth testing: `posts` posts with it averaged `avg_engagement_rate` vs `baseline_rate`."""

    kind: Literal["trait", "media", "hour"]
    key: str  # trait key, media kind (none | image | video | link), or the block's first local hour
    posts: int
    avg_engagement_rate: float
    baseline_rate: float


class WhatWorkedSection(BaseModel):
    audience_id: uuid.UUID | None
    audience_code: str | None
    time_zone: str
    posts: int  # published in the period
    measured: int  # with impressions
    enough: bool  # measured >= min_measured; otherwise show "not enough data yet"
    top_posts: list[WhatWorkedPost]
    lines: list[WhatWorkedLine]


class WhatWorkedOut(BaseModel):
    days: int
    window_days: int
    min_measured: int
    hour_block: int
    sections: list[WhatWorkedSection]


class BestTimeSlot(BaseModel):
    weekday: int  # 0 = Monday, in `BestTimesOut.time_zone`
    hour: int  # 0-23, in `BestTimesOut.time_zone`
    posts: int  # measured posts published in this slot
    avg_engagement_rate: float  # mean of (reactions+comments+reposts+saves) / impressions per post


class BestTimesOut(BaseModel):
    time_zone: str  # the audience's zone, or the workspace zone for posts without an audience
    audience_id: uuid.UUID | None = None
    days: int
    window_days: int  # measurements compared at this age (0 = latest measurement)
    measured: int  # measured posts with impressions in the window
    min_posts: int  # a slot needs at least this many posts to be suggested
    slots: list[BestTimeSlot]  # best first, at most 3; empty when there is not enough data yet


class ReportTimeGroup(BaseModel):
    """Weekday and hour buckets of posts that share one clock: one audience, or all on the workspace clock."""

    key: str  # audience id, "none" (posts without an audience) or "workspace"
    label: str | None = None  # audience code
    time_zone: str  # the zone the weekday and hour are read in
    weekend_days: list[int]
    posts: int
    by_weekday: list[ReportBucket]  # 0 = Monday ... 6 = Sunday
    by_hour: list[ReportBucket]  # 0-23


class ReportOut(BaseModel):
    start: date
    end: date
    time_zone: str  # workspace zone: the period's boundaries and times of posts without an audience
    audience_id: uuid.UUID | None = None  # the filter, when one was given
    time_zones: list[str]  # every zone used for weekday/hour buckets (one entry = like compared with like)
    weekend_days: list[int]  # the weekend marked in `by_weekday` (filtered audience, else default audience)
    window_days: int  # measurements are taken at this age after publishing (0 = latest)
    window_tolerance_days: int  # a measurement further than this from the window is counted in `off_window`
    off_window: (
        int  # measured posts old enough for the window whose measurement is outside window +/- tolerance
    )
    preliminary: int = 0  # measured posts younger than the window (numbers still growing; not comparable yet)
    totals: ReportBucket
    trend: list[ReportBucket]  # per week
    by_campaign: list[ReportBucket]
    by_audience: list[ReportBucket]
    clock: Literal["audience", "workspace"] = "audience"  # how `by_time` reads publish times
    # One group per audience (each in its own zone) with clock=audience; a single workspace group otherwise.
    # Never mixes zones inside a group, so an hour always means the same clock.
    by_time: list[ReportTimeGroup] = []
    by_weekday: list[ReportBucket]  # all posts together, each in its audience's zone (kept for API users)
    by_hour: list[ReportBucket]
    by_media: list[ReportBucket]
    top_posts: list[ReportPost]
    unmeasured: list[ReportPost]  # published, no metrics yet


# ---- Post templates (FR-12) ----


def _template_body(v: str) -> str:
    """Like a post body, but empty is allowed (a template may be a link card only)."""
    if len(v) > POST_MAX_CHARS:
        raise ValueError(f"body must be at most {POST_MAX_CHARS} characters")
    return v


class TemplateCreate(Strict):
    name: str = Field(min_length=1, max_length=80)
    body: str = Field(default="", max_length=POST_MAX_CHARS)
    link: LinkCard | None = None
    campaign_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        if not _reject_controls(v).strip():
            raise ValueError("name must not be empty")
        return v.strip()

    @field_validator("body")
    @classmethod
    def _check_body(cls, v: str) -> str:
        return _template_body(v)

    @field_validator("tags")
    @classmethod
    def _check_tags(cls, v: list[str]) -> list[str]:
        cleaned = _clean_tags(v)
        return cleaned or []


class TemplateUpdate(Strict):
    """Only sent fields change. Send null for link/campaign_id to clear; leave the field out to keep it."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    body: str | None = Field(default=None, max_length=POST_MAX_CHARS)
    link: LinkCard | None = None
    campaign_id: uuid.UUID | None = None
    tags: list[str] | None = Field(default=None, max_length=10)

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str | None) -> str | None:
        if v is not None and not _reject_controls(v).strip():
            raise ValueError("name must not be empty")
        return v.strip() if v else v

    @field_validator("body")
    @classmethod
    def _check_body(cls, v: str | None) -> str | None:
        return None if v is None else _template_body(v)

    @field_validator("tags")
    @classmethod
    def _check_tags(cls, v: list[str] | None) -> list[str] | None:
        return _clean_tags(v)


class TemplateOut(BaseModel):
    id: uuid.UUID
    name: str
    body: str
    link: LinkCard | None
    campaign_id: uuid.UUID | None
    campaign_name: str | None
    tags: list[str]
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime
    use_count: int
    archived_at: datetime | None


class TemplateUseOut(BaseModel):
    """Filled payload for a new draft. No post is created; the client still saves."""

    body: str
    link: LinkCard | None
    campaign_id: uuid.UUID | None
    hashtags_in_body: list[str]
    placeholders_left: list[str]


class StarterImportOut(BaseModel):
    """Result of importing the format starter pack (FR-12 / #79)."""

    added: int
    skipped: int
    total: int


class SaveAsTemplateRequest(Strict):
    name: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        if not _reject_controls(v).strip():
            raise ValueError("name must not be empty")
        return v.strip()

    @field_validator("tags")
    @classmethod
    def _check_tags(cls, v: list[str]) -> list[str]:
        cleaned = _clean_tags(v)
        return cleaned or []


# ---- workspace settings export / import (no DB ids, no secrets) ----


class SettingsExportTemplate(Strict):
    name: str = Field(min_length=1, max_length=80)
    body: str = Field(default="", max_length=POST_MAX_CHARS)
    link: LinkCard | None = None
    tags: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        if not _reject_controls(v).strip():
            raise ValueError("name must not be empty")
        return v.strip()

    @field_validator("body")
    @classmethod
    def _check_body(cls, v: str) -> str:
        return _template_body(v)

    @field_validator("tags")
    @classmethod
    def _check_tags(cls, v: list[str]) -> list[str]:
        return _clean_tags(v) or []


class SettingsExportAudience(Strict):
    name: str = Field(min_length=1, max_length=80)
    code: str = Field(min_length=1, max_length=16)
    time_zone: str = Field(min_length=1, max_length=64)
    weekend_days: list[int] = Field(default_factory=lambda: [5, 6], max_length=7)
    is_default: bool = False

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        v = _reject_controls(v).strip()
        if not v:
            raise ValueError("name must not be empty")
        return v

    @field_validator("code")
    @classmethod
    def _check_code(cls, v: str) -> str:
        v = v.strip().upper()
        if not _AUDIENCE_CODE.match(v):
            raise ValueError("code: letters, digits, '_' or '-', up to 16 characters")
        return v

    @field_validator("time_zone")
    @classmethod
    def _check_tz(cls, v: str) -> str:
        if v not in _time_zones():
            raise ValueError("unknown time zone")
        return v

    @field_validator("weekend_days")
    @classmethod
    def _check_days(cls, v: list[int]) -> list[int]:
        return _check_weekend(v) or []


class SettingsExportWebhook(Strict):
    url: str = Field(min_length=1, max_length=2048)
    include_text: bool = False
    # True when export dropped a query string or fragment (often a token). Import still applies the bare URL.
    query_removed: bool = False

    @field_validator("url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        return WebhookIn._check_url(v)


class SettingsExportWorkspace(Strict):
    name: str = Field(min_length=1, max_length=200)
    timezone: str = Field(min_length=1, max_length=64)
    require_approval: bool
    weekly_digest: bool

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        v = _reject_controls(v).strip()
        if not v:
            raise ValueError("name must not be empty")
        return v

    @field_validator("timezone")
    @classmethod
    def _check_tz(cls, v: str) -> str:
        if v not in _time_zones():
            raise ValueError("unknown time zone")
        return v


class SettingsExportPayload(Strict):
    """Portable workspace settings. No secrets, tokens, members, posts or database ids."""

    format: Literal["heardloop-settings"]
    version: Literal[1]
    app_version: str = Field(min_length=1, max_length=32)
    exported_at: datetime
    workspace: SettingsExportWorkspace
    templates: list[SettingsExportTemplate] = Field(default_factory=list, max_length=500)
    hashtags: list[str] = Field(default_factory=list, max_length=200)
    audiences: list[SettingsExportAudience] = Field(default_factory=list, max_length=20)
    webhook: SettingsExportWebhook | None = None
    appearance: UiPrefs

    @field_validator("hashtags")
    @classmethod
    def _check_hashtags(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in v:
            tag = HashtagIn(tag=raw).tag
            key = tag.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(tag)
        return out


class SettingsImportApply(Strict):
    workspace: bool = True
    templates: bool = True
    hashtags: bool = True
    audiences: bool = True
    webhook: bool = True
    appearance: bool = True


class SettingsImportRequest(SettingsExportPayload):
    apply: SettingsImportApply


class SettingsImportFieldChange(BaseModel):
    field: str
    from_value: Any = Field(validation_alias="from", serialization_alias="from")
    to_value: Any = Field(validation_alias="to", serialization_alias="to")

    model_config = ConfigDict(populate_by_name=True)


class SettingsImportPreviewOut(BaseModel):
    workspace: list[SettingsImportFieldChange]
    templates_add: list[str]
    templates_update: list[str]
    hashtags_add: list[str]
    audiences_add: list[str]
    audiences_update: list[str]
    webhook: Literal["will_be_set", "already_configured", "none"]
    webhook_query_removed: bool = False
    appearance: bool


class SettingsImportOut(BaseModel):
    applied: SettingsImportApply
    webhook_secret: str | None = None  # shown once when a webhook was newly configured


class VoiceProfileOut(BaseModel):
    voice: str
    audience: str
    story_bank: list[str]
    topics: list[str]
    never_say: list[str]
    private_notes: str
    share_what_worked: bool
    is_empty: bool
    can_edit: bool
    # True when the installation AI provider is a cloud one (profile text would leave the machine).
    ai_is_cloud: bool = False
    updated_at: str | None = None


class VoiceProfileDiffLine(BaseModel):
    op: Literal["add", "remove", "same"]
    text: str


class VoiceProfileImportFile(BaseModel):
    key: Literal["voice", "audience", "story_bank", "rules"]
    name: str
    present: bool
    changed: bool
    diff: list[VoiceProfileDiffLine]


class VoiceProfileImportPreviewOut(BaseModel):
    files: list[VoiceProfileImportFile]


class VoiceProfileUpdate(Strict):
    voice: str = Field(default="", max_length=10_000)
    audience: str = Field(default="", max_length=10_000)
    story_bank: list[str] = Field(default_factory=list, max_length=50)
    topics: list[str] = Field(default_factory=list, max_length=40)
    never_say: list[str] = Field(default_factory=list, max_length=100)
    private_notes: str = Field(default="", max_length=10_000)
    share_what_worked: bool = True

    @field_validator("voice", "audience", "private_notes")
    @classmethod
    def _profile_text(cls, v: str) -> str:
        return _reject_controls(v, allow_newline=True)

    @field_validator("story_bank")
    @classmethod
    def _stories(cls, items: list[str]) -> list[str]:
        out: list[str] = []
        for raw in items:
            s = _reject_controls(raw, allow_newline=True).strip()
            if not s:
                continue
            if len(s) > 2_000:
                raise ValueError("story bank item too long")
            out.append(s)
            if len(out) > 50:
                raise ValueError("too many story bank items")
        return out

    @field_validator("topics")
    @classmethod
    def _topics(cls, items: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in items:
            s = _reject_controls(raw).strip()
            if not s:
                continue
            if len(s) > 80:
                raise ValueError("topic too long")
            key = s.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(s)
            if len(out) > 40:
                raise ValueError("too many topics")
        return out

    @field_validator("never_say")
    @classmethod
    def _never(cls, items: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in items:
            s = _reject_controls(raw).strip()
            if not s:
                continue
            if len(s) > 64:
                raise ValueError("never-say word too long")
            key = s.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(s)
            if len(out) > 100:
                raise ValueError("too many never-say words")
        return out
