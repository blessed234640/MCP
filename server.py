import os
import re
from curl_cffi import requests
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("hh-ru")

BASE = "https://api.hh.ru"
TOKEN = os.environ.get("HH_TOKEN")
PROXY = os.environ.get("HH_PROXY")
CLIENT_ID = os.environ.get("HH_CLIENT_ID")
CLIENT_SECRET = os.environ.get("HH_CLIENT_SECRET")

EXPERIENCE = {"noExperience", "between1And3", "between3And6", "moreThan6"}
EMPLOYMENT = {"full", "part", "project", "volunteer", "probation"}
SCHEDULE = {"fullDay", "shift", "flexible", "remote", "flyInFlyOut"}
ORDER = {"publication_time", "salary_desc", "salary_asc", "relevance"}

_cached_token = None


def _token():
    global _cached_token
    if TOKEN:
        return TOKEN
    if _cached_token:
        return _cached_token
    if CLIENT_ID and CLIENT_SECRET:
        r = requests.post(
            f"{BASE}/token",
            data={
                "grant_type": "client_credentials",
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
            },
            impersonate="chrome120",
            timeout=30,
        )
        r.raise_for_status()
        _cached_token = r.json()["access_token"]
        return _cached_token
    return None


def _get(path, params=None):
    headers = {"Accept": "application/json"}
    tok = _token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    kwargs = {
        "params": params,
        "headers": headers,
        "impersonate": "chrome120",
        "timeout": 30,
    }
    if PROXY:
        kwargs["proxies"] = {"http": PROXY, "https": PROXY}
    r = requests.get(f"{BASE}{path}", **kwargs)
    if r.status_code == 403:
        raise RuntimeError(
            "hh.ru вернул 403 на данные о вакансиях: текущий IP в чёрном списке поиска. "
            "Задайте OAuth-токен в переменной HH_TOKEN (см. https://dev.hh.ru) "
            "или зайдите из другой сети (например, мобильного интернета)."
        )
    r.raise_for_status()
    return r.json()


def _strip_html(text):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _fmt_salary(s):
    if not s:
        return "не указана"
    frm, to, cur = s.get("from"), s.get("to"), s.get("currency", "")
    if frm and to:
        return f"{frm}–{to} {cur}"
    if frm:
        return f"от {frm} {cur}"
    if to:
        return f"до {to} {cur}"
    return "не указана"


@mcp.tool()
def search_vacancies(
    text: str,
    area: int = None,
    salary: int = None,
    only_with_salary: bool = False,
    experience: str = None,
    employment: str = None,
    schedule: str = None,
    order_by: str = "relevance",
    per_page: int = 20,
    page: int = 0,
) -> dict:
    """Найти вакансии на hh.ru.

    text: поисковый запрос (например "python разработчик").
    area: id региона (1=Москва, 2=СПб, 113=Россия). Найти id можно через find_area_id.
    salary: желаемая зарплата в рублях.
    only_with_salary: только вакансии с указанной зарплатой.
    experience: noExperience | between1And3 | between3And6 | moreThan6.
    employment: full | part | project | volunteer | probation.
    schedule: fullDay | shift | flexible | remote | flyInFlyOut (remote = удалёнка).
    order_by: relevance | publication_time | salary_desc | salary_asc.
    per_page: сколько вакансий вернуть (макс 100).
    """
    params = {
        "text": text,
        "per_page": min(per_page, 100),
        "page": page,
        "order_by": order_by if order_by in ORDER else "relevance",
    }
    if area is not None:
        params["area"] = area
    if salary is not None:
        params["salary"] = salary
    if only_with_salary:
        params["only_with_salary"] = "true"
    if experience in EXPERIENCE:
        params["experience"] = experience
    if employment in EMPLOYMENT:
        params["employment"] = employment
    if schedule in SCHEDULE:
        params["schedule"] = schedule

    data = _get("/vacancies", params)
    items = []
    for v in data.get("items", []):
        items.append({
            "id": v.get("id"),
            "name": v.get("name"),
            "employer": (v.get("employer") or {}).get("name"),
            "area": (v.get("area") or {}).get("name"),
            "salary": _fmt_salary(v.get("salary")),
            "schedule": (v.get("schedule") or {}).get("name"),
            "experience": (v.get("experience") or {}).get("name"),
            "published_at": v.get("published_at"),
            "url": v.get("alternate_url"),
        })
    return {
        "found": data.get("found"),
        "pages": data.get("pages"),
        "page": data.get("page"),
        "items": items,
    }


@mcp.tool()
def get_vacancy(vacancy_id: str) -> dict:
    """Получить полное описание вакансии по её id (id берётся из search_vacancies)."""
    v = _get(f"/vacancies/{vacancy_id}")
    return {
        "id": v.get("id"),
        "name": v.get("name"),
        "employer": (v.get("employer") or {}).get("name"),
        "area": (v.get("area") or {}).get("name"),
        "salary": _fmt_salary(v.get("salary")),
        "experience": (v.get("experience") or {}).get("name"),
        "employment": (v.get("employment") or {}).get("name"),
        "schedule": (v.get("schedule") or {}).get("name"),
        "key_skills": [s.get("name") for s in v.get("key_skills", [])],
        "description": _strip_html(v.get("description")),
        "published_at": v.get("published_at"),
        "url": v.get("alternate_url"),
    }


@mcp.tool()
def find_area_id(name: str) -> list:
    """Найти id региона/города по названию для фильтра area в search_vacancies."""
    areas = _get("/areas")
    needle = name.strip().lower()
    matches = []

    def walk(node, path):
        cur = path + [node.get("name", "")]
        if needle in (node.get("name") or "").lower():
            matches.append({"id": node.get("id"), "name": " / ".join(p for p in cur if p)})
        for child in node.get("areas", []):
            walk(child, cur)

    for country in areas:
        walk(country, [])
    return matches[:30]


TV_BASE = "http://opendata.trudvsem.ru/api/v1"


def _tv_salary(v):
    lo, hi = v.get("salary_min"), v.get("salary_max")
    cur = (v.get("currency") or "").strip("«». ")
    if lo and hi:
        return f"{lo}–{hi} {cur}".strip()
    if lo:
        return f"от {lo} {cur}".strip()
    if hi:
        return f"до {hi} {cur}".strip()
    return v.get("salary") or "не указана"


@mcp.tool()
def search_trudvsem(
    text: str,
    region_code: str = None,
    salary_from: int = None,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """Поиск вакансий на портале «Работа России» (trudvsem.ru). Открытое API, без ключа.

    text: поисковый запрос (например "python разработчик").
    region_code: код субъекта РФ (7700000000000=Москва, 7800000000000=СПб, 5400000000000=Новосибирская обл.).
    salary_from: минимальная зарплата в рублях (фильтр по нижней границе вилки).
    limit: сколько вакансий вернуть (макс 100).
    """
    path = f"/vacancies/region/{region_code}" if region_code else "/vacancies"
    r = requests.get(
        f"{TV_BASE}{path}",
        params={"text": text, "limit": min(limit, 100), "offset": offset},
        impersonate="chrome120",
        timeout=30,
    )
    r.raise_for_status()
    d = r.json()
    results = (d.get("results") or {}).get("vacancies") or []
    items = []
    for w in results:
        v = w.get("vacancy", {})
        if salary_from and v.get("salary_min") and v["salary_min"] < salary_from:
            continue
        items.append({
            "name": v.get("job-name"),
            "company": (v.get("company") or {}).get("name"),
            "region": (v.get("region") or {}).get("name"),
            "salary": _tv_salary(v),
            "schedule": v.get("schedule"),
            "experience_years": (v.get("requirement") or {}).get("experience"),
            "duty": _strip_html(v.get("duty"))[:400],
            "url": v.get("vac_url"),
        })
    return {"total": (d.get("meta") or {}).get("total"), "items": items}


SJ_BASE = "https://api.superjob.ru/2.0"
SJ_KEY = os.environ.get("SUPERJOB_APP_KEY")


def _sj_salary(v):
    lo, hi = v.get("payment_from"), v.get("payment_to")
    cur = v.get("currency") or "rub"
    if lo and hi:
        return f"{lo}–{hi} {cur}"
    if lo:
        return f"от {lo} {cur}"
    if hi:
        return f"до {hi} {cur}"
    return "не указана"


@mcp.tool()
def find_superjob_town(name: str) -> list:
    """Найти id города SuperJob по названию (для параметра town в search_superjob)."""
    r = requests.get(
        f"{SJ_BASE}/towns/",
        params={"keyword": name, "all": 1},
        impersonate="chrome120",
        timeout=30,
    )
    r.raise_for_status()
    return [{"id": t["id"], "title": t["title"]} for t in r.json().get("objects", [])][:30]


@mcp.tool()
def search_superjob(
    keyword: str,
    town: int = None,
    payment_from: int = None,
    only_with_salary: bool = False,
    count: int = 20,
    page: int = 0,
) -> dict:
    """Поиск вакансий на SuperJob.ru.

    Требует ключ приложения в переменной окружения SUPERJOB_APP_KEY (получить на https://api.superjob.ru).
    keyword: поисковый запрос (например "python разработчик").
    town: id города (4=Москва, 14=СПб). Найти id можно через find_superjob_town.
    payment_from: минимальная зарплата в рублях.
    only_with_salary: только вакансии с указанной зарплатой.
    count: сколько вакансий вернуть (макс 100).
    """
    if not SJ_KEY:
        raise RuntimeError(
            "Не задан ключ SuperJob. Получите app_key (Secret key) на https://api.superjob.ru "
            "и пропишите его в переменной окружения SUPERJOB_APP_KEY."
        )
    params = {"keyword": keyword, "count": min(count, 100), "page": page}
    if town is not None:
        params["town"] = town
    if payment_from is not None:
        params["payment_from"] = payment_from
    if only_with_salary:
        params["no_agreement"] = 1
    r = requests.get(
        f"{SJ_BASE}/vacancies/",
        params=params,
        headers={"X-Api-App-Id": SJ_KEY},
        impersonate="chrome120",
        timeout=30,
    )
    r.raise_for_status()
    d = r.json()
    items = []
    for v in d.get("objects", []):
        items.append({
            "id": v.get("id"),
            "name": v.get("profession"),
            "company": v.get("firm_name"),
            "town": (v.get("town") or {}).get("title"),
            "salary": _sj_salary(v),
            "type_of_work": (v.get("type_of_work") or {}).get("title"),
            "experience": (v.get("experience") or {}).get("title"),
            "requirements": _strip_html(v.get("candidat"))[:300],
            "url": v.get("link"),
        })
    return {"total": d.get("total"), "more": d.get("more"), "items": items}


def _remotive(query, limit):
    out = []
    terms = [t for t in query.lower().split() if len(t) > 2]
    j = requests.get("https://remotive.com/api/remote-jobs",
                     params={"category": "software-dev", "limit": 100},
                     impersonate="chrome120", timeout=30).json()
    for v in j.get("jobs", []):
        hay = (v.get("title", "") + " " + " ".join(v.get("tags", []))).lower()
        if terms and not any(t in hay for t in terms):
            continue
        out.append({
            "source": "Remotive",
            "name": v.get("title"),
            "company": v.get("company_name"),
            "location": v.get("candidate_required_location"),
            "salary": v.get("salary") or "не указана",
            "job_type": v.get("job_type"),
            "url": v.get("url"),
        })
        if len(out) >= limit:
            break
    return out


def _remoteok(query, limit):
    out = []
    arr = requests.get("https://remoteok.com/api", impersonate="chrome120", timeout=30).json()
    q = query.lower()
    for v in arr[1:]:
        hay = (v.get("position", "") + " " + " ".join(v.get("tags", []))).lower()
        if q not in hay:
            continue
        lo, hi = v.get("salary_min"), v.get("salary_max")
        sal = f"{lo}–{hi} USD" if lo and hi else "не указана"
        out.append({
            "source": "RemoteOK",
            "name": v.get("position"),
            "company": v.get("company"),
            "location": v.get("location") or "Remote",
            "salary": sal,
            "job_type": ", ".join(v.get("tags", [])[:5]),
            "url": v.get("url"),
        })
        if len(out) >= limit:
            break
    return out


def _jobicy(query, limit):
    out = []
    j = requests.get("https://jobicy.com/api/v2/remote-jobs",
                     params={"tag": query, "count": min(limit, 50)},
                     impersonate="chrome120", timeout=30).json()
    for v in j.get("jobs", [])[:limit]:
        out.append({
            "source": "Jobicy",
            "name": v.get("jobTitle"),
            "company": v.get("companyName"),
            "location": v.get("jobGeo"),
            "salary": "не указана",
            "job_type": f"{v.get('jobLevel') or ''} {v.get('jobType') or ''}".strip(),
            "url": v.get("url"),
        })
    return out


@mcp.tool()
def search_remote_jobs(query: str, limit: int = 15) -> dict:
    """Поиск удалённых вакансий в международных источниках (Remotive, RemoteOK, Jobicy).

    Открытые API без ключа. В основном англоязычные IT-вакансии с удалённым форматом.
    query: поисковый запрос на английском (например "python", "backend", "django").
    limit: сколько вакансий с каждого источника (по умолчанию 15).

    Важно: многие международные компании не нанимают резидентов РФ. Проверяйте
    поле location и требования — часто нужна релокация или конкретная юрисдикция.
    """
    items, errors = [], {}
    for name, fn in (("Remotive", _remotive), ("RemoteOK", _remoteok), ("Jobicy", _jobicy)):
        try:
            items.extend(fn(query, limit))
        except Exception as e:
            errors[name] = str(e)[:120]
    return {"count": len(items), "errors": errors, "items": items}


if __name__ == "__main__":
    mcp.run(transport="stdio")
