"""Use explicit fields from official listings before free-form JD mentions."""
from dataclasses import dataclass
import re
from urllib.parse import urlparse


CITIES = (
    "北京", "上海", "深圳", "广州", "杭州", "成都", "南京", "武汉", "西安", "苏州",
    "长沙", "厦门", "重庆", "天津", "郑州", "合肥", "青岛", "大连", "珠海", "东莞",
    "宁波", "无锡", "济南", "福州", "佛山", "南昌", "沈阳", "昆明", "香港", "澳门",
)
_CITY = re.compile("|".join(CITIES))
_LOCATION = re.compile(r"(?:工作地点|工作城市|工作地址|办公地点|所在城市|城市|地点)\s*[：:]\s*([^\n|｜;；。]{1,80})")
_TYPE = re.compile(r"(?:招聘类型|招聘类别|职位类别|岗位类型)\s*[：:]\s*(校园招聘|校招|应届生|社会招聘|社招|(?:日常|暑期)?实习生?|兼职|全职|正式)")


def labelled_city(text: str) -> str | None:
    match = _LOCATION.search(text)
    if not match:
        return None
    value = re.split(r"\s+(?=\S{2,8}[：:])|招聘类型|岗位职责|职位描述|工作职责|任职要求|团队介绍", match[1])[0]
    cities = list(dict.fromkeys(_CITY.findall(value)))
    return "、".join(cities) or value.strip() or None


def extract_city(text: str) -> str | None:
    explicit = labelled_city(text)
    if explicit:
        return explicit
    for line in text.splitlines()[:6]:
        if _CITY.fullmatch(line.strip().removesuffix("市")):
            return line.strip().removesuffix("市")
    match = _CITY.search(text)
    return match[0] if match else None


def labelled_type(text: str) -> str | None:
    match = _TYPE.search(text)
    return match[1] if match else None


def conflicting_cohort(title: str, text: str) -> bool:
    """Reject clear contradictions between a single advertised class and the required class range."""
    cohorts = re.findall(r"(?<!\d)(?:20)?(\d{2})\s*届", title)
    if len(cohorts) != 1 or re.search(r"\d\s*[-至~–/、]\s*\d", title):
        return False
    requirements = re.split(r"任职要求|职位要求|任职资格|岗位要求", text, maxsplit=1)
    if len(requirements) < 2:
        return False
    ranges = re.findall(
        r"(?<!\d)(20\d{2})\s*[-至~–]\s*(20\d{2})\s*届\s*(?:应届|毕业|本科|硕士)",
        requirements[1],
    )
    return bool(ranges) and not any(int(a) <= 2000 + int(cohorts[0]) <= int(b) for a, b in ranges)


@dataclass(frozen=True)
class Recruitment:
    channel: str
    label: str | None
    employment: str | None
    evidence: str | None


_INTERN = re.compile(r"(?:日常|暑期|寒假)?实习生?|\b(?:internship|intern)\b", re.I | re.ASCII)
_SOCIAL = re.compile(r"社会招聘|社招|experienced|off[-_]?campus|/social/", re.I)
_CAMPUS = re.compile(r"校园招聘|校招|应届(?:生|毕业生)?|(?:20)?\d{2}\s*届|\b(?:graduate|campus)\b", re.I | re.ASCII)


def recruitment(title: str, text: str, url: str | None = None) -> Recruitment:
    """Reconstruct the same facts for raw listings, parsed jobs and legacy rows."""
    project = re.search(r"招聘项目[：:]\s*([^\n|；]{1,90})", text)
    field = labelled_type(text)
    primary = " ".join([field or "", project[1] if project else "", title])
    work = re.search(r"全职|兼职|正式", primary)
    employment = ("全职" if work[0] == "正式" else work[0]) if work else None
    if match := _INTERN.search(primary):
        return Recruitment("internship", match[0] if "实习" in match[0] else "实习", "实习", match[0])
    if match := _SOCIAL.search(primary):
        return Recruitment("social", field if field in ("社会招聘", "社招") else "社招", employment, match[0])
    if conflicting_cohort(title, text):
        return Recruitment("conflict", field, employment, "标题与任职要求的毕业届别冲突")
    # Experience in an internship is not an offer for an internship.
    if not _CAMPUS.search(primary) and re.search(r"招聘实习生|实习时长|实习至少|每周到岗.{0,6}天.{0,6}实习", text):
        return Recruitment("internship", "实习", "实习", "实习安排")
    for source in (primary, urlparse(url or "").path, text):
        if match := _SOCIAL.search(source):
            return Recruitment("social", "社招", employment, match[0])
        if match := _CAMPUS.search(source):
            label = "校园招聘" if match[0] == "校园招聘" else "校招"
            return Recruitment("campus", label, employment, match[0])
    return Recruitment("unknown", employment, employment, None)
