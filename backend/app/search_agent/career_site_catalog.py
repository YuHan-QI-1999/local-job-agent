from __future__ import annotations

from datetime import datetime, timezone
from sqlite3 import Connection

from app.search_agent.industries import EXTRA_SITES, PORTALS


# Only entries that passed a real list -> unique detail URL -> complete JD run
# are used by official-site searches.
VERIFIED_CAREER_SITES = {
    "字节跳动": ("https://jobs.bytedance.com/experienced/", "https://jobs.bytedance.com/experienced/position?keywords={keyword}"),
    "腾讯": ("https://careers.tencent.com/zh-cn/", None),
    "美团": ("https://zhaopin.meituan.com/", None),
    "百度": ("https://talent.baidu.com/jobs/social", None),
    "小红书": ("https://job.xiaohongshu.com/", "https://job.xiaohongshu.com/social/position?positionName={keyword}"),
    "快手": ("https://zhaopin.kuaishou.cn/", None),
    "蚂蚁集团": ("https://talent.antgroup.com/", "https://talent.antgroup.com/off-campus?search={keyword}"),
    "哔哩哔哩": ("https://jobs.bilibili.com/", "https://jobs.bilibili.com/social/positions?type={keyword}"),
    "小米": ("https://hr.xiaomi.com/job", "https://hr.xiaomi.com/website/opportunities.html"),
    "滴滴": ("https://talent.didiglobal.com/", None),
    "华为": ("https://career.huawei.com/cn/social-recruitment", None),
    "vivo": ("https://career.vivo.com/jobs", None),
    "阅文集团": ("https://join.yuewen.com/social", None),
}


CAMPUS2026_SOURCE = (
    "Campus2026",
    "https://github.com/namewyf/Campus2026",
)
VOICE2026_SOURCE = (
    "0voice-2026春招汇总",
    "https://github.com/0voice/2026-Computer-Spring-Recruitment-Job-Compilation",
)
CAMPUS_CAREERS_SOURCE = (
    "CampusCareers-智驾与开发岗",
    "https://github.com/leijobs/CampusCareers",
)
CV_COMPANY_SOURCE = (
    "CV-Company-List",
    "https://github.com/amusi/CV-Company-List",
)
EMBODIED_AI_SOURCE = (
    "Xbotics具身智能招聘汇总",
    "https://github.com/Xbotics-Embodied-AI-club/Xbotics-Embodied-AI-Job",
)


# GitHub directories are discovery feeds, not authorities. These company-owned
# or branded URLs remain quarantined until our own real collection check passes.
DOMESTIC_CAREER_SITE_CANDIDATES = {
    "阿里巴巴": ("https://talent.alibaba.com/", *CAMPUS2026_SOURCE),
    "京东": ("https://campus.jd.com/", *CAMPUS2026_SOURCE),
    "拼多多": ("https://careers.pddglobalhr.com/", *CAMPUS2026_SOURCE),
    "网易游戏": ("https://game.campus.163.com/", *CAMPUS2026_SOURCE),
    "OPPO": ("https://careers.oppo.com/", *CAMPUS2026_SOURCE),
    "米哈游": ("https://jobs.mihoyo.com/", *CAMPUS2026_SOURCE),
    "完美世界": ("https://recruit.games.wanmei.com/", *CAMPUS2026_SOURCE),
    "叠纸游戏": ("https://career.papegames.com/", *CAMPUS2026_SOURCE),
    "理想汽车": ("https://www.lixiang.com/careers", *CAMPUS2026_SOURCE),
    "联想": ("https://talent.lenovo.com.cn/", *CAMPUS2026_SOURCE),
    "吉利汽车": ("https://campus.geely.com/", *CAMPUS2026_SOURCE),
    "招商银行": ("https://career.cmbchina.com/", *CAMPUS2026_SOURCE),
    "平安银行": ("https://campus.pingan.com/", *CAMPUS2026_SOURCE),
    "金山软件/WPS": ("https://join.wps.cn/", *CAMPUS2026_SOURCE),
    "深信服": ("https://hr.sangfor.com/", *CAMPUS2026_SOURCE),
    "七牛云": ("https://campus.qiniu.com/", *CAMPUS2026_SOURCE),
    "帆软": ("https://join.fanruan.com/", *CAMPUS2026_SOURCE),
    "大疆创新": ("https://we.dji.com/zh-CN/", *VOICE2026_SOURCE),
    "拓竹科技": ("https://careers.bambulab.com/", *VOICE2026_SOURCE),
    "贝壳找房": ("https://talent.ke.com/", *VOICE2026_SOURCE),
    "携程集团": ("https://job.ctrip.com/", *VOICE2026_SOURCE),
    "影石Insta360": ("https://www.insta360.com/careers", *VOICE2026_SOURCE),
    "商汤科技": ("https://www.sensetime.com/cn/careers", *VOICE2026_SOURCE),
    "小马智行": ("https://www.pony.ai/careers", *VOICE2026_SOURCE),
    "第四范式": ("https://www.4paradigm.com/careers", *VOICE2026_SOURCE),
    "Momenta": ("https://www.momenta.cn/join.html", *CAMPUS_CAREERS_SOURCE),
    "海康威视": ("https://talent.hikvision.com/", *CAMPUS_CAREERS_SOURCE),
    "大华股份": ("https://www.dahuatech.com/about/join.html", *CV_COMPANY_SOURCE),
    "中兴通讯": ("https://job.zte.com.cn/cn/", *CAMPUS_CAREERS_SOURCE),
    "美的集团": ("https://careers.midea.com/schoolOut", *CAMPUS_CAREERS_SOURCE),
    "新华三/H3C": ("https://career.h3c.com/", *CV_COMPANY_SOURCE),
    "同花顺": ("http://job.10jqka.com.cn/", *CV_COMPANY_SOURCE),
    "酷家乐": ("https://www.kujiale.com/pub/hr-recruit/social/index", *CV_COMPANY_SOURCE),
    "多益网络": ("https://sz.duoyi.com/v40/sz-index.html", *CV_COMPANY_SOURCE),
    "欢聚集团": ("https://hr.yy.com/", *CV_COMPANY_SOURCE),
    "宇树科技": ("https://www.unitree.com/cn/position/", *EMBODIED_AI_SOURCE),
    "地平线机器人": ("https://www.horizon.auto/about?tp=5", *CAMPUS_CAREERS_SOURCE),
    "爱奇艺": ("https://careers.iqiyi.com/", *CV_COMPANY_SOURCE),
    "三七互娱": ("https://zhaopin.37.com/", *CV_COMPANY_SOURCE),
    "CVTE视源股份": ("https://hr.cvte.com/", *CV_COMPANY_SOURCE),
    "文远知行": ("https://zh.weride.ai/zh/careers", *CAMPUS_CAREERS_SOURCE),
    "京东方/BOE": ("https://career.boe.com/", *CV_COMPANY_SOURCE),
    "美图公司": ("https://hr.meitu.com/", *CV_COMPANY_SOURCE),
    "旷视科技": ("https://www.megvii.com/join_us", *CV_COMPANY_SOURCE),
    "中国电信": ("https://job.chinatelecom.com.cn/wt/TELE/web/index#/", *CV_COMPANY_SOURCE),
    "得物": ("https://careers.dewu.com/", "公开官网核对", "https://careers.dewu.com/"),
    "喜马拉雅": ("https://jobs.ximalaya.com/", "公开官网核对", "https://jobs.ximalaya.com/"),
    "唯品会": ("https://job.vip.com/", "公开官网核对", "https://job.vip.com/"),
}


# Recommendation names are often shorter than the company names used by the
# official recruitment site. Keep that vocabulary mismatch out of business
# logic and resolve both names to one registry entry.
CAREER_SITE_ALIASES = {
    "阿里": "阿里巴巴",
    "网易": "网易游戏",
    "携程": "携程集团",
    "商汤": "商汤科技",
    "阅文": "阅文集团",
    "小鹏": "小鹏汽车",
    "金山软件": "金山软件/WPS",
    "WPS": "金山软件/WPS",
    "CVTE": "CVTE视源股份",
    "得物App": "得物",
}


for name, url in PORTALS.items():
    DOMESTIC_CAREER_SITE_CANDIDATES.pop(name, None)
    VERIFIED_CAREER_SITES[name] = (url, None)
for name, url in EXTRA_SITES.items():
    DOMESTIC_CAREER_SITE_CANDIDATES[name] = (url, "企业招聘页", url)

OFFICIAL_CAREER_URLS = {name: value[0] for name, value in VERIFIED_CAREER_SITES.items()}


def seed_career_site_registry(conn: Connection) -> None:
    now = datetime.now(timezone.utc).isoformat()
    verified_rows = [
        (name, career_url, search_template, now, now)
        for name, (career_url, search_template) in VERIFIED_CAREER_SITES.items()
    ]
    conn.executemany(
        """INSERT INTO career_site_registry
           (company_name, career_url, search_url_template, status, supports_detail,
            country_code, source_name, source_url, success_count, failure_count, created_at, updated_at)
           VALUES (?, ?, ?, 'verified', 1, 'CN', '本地真实采集验证', NULL, 0, 0, ?, ?)
           ON CONFLICT(company_name) DO UPDATE SET
             career_url=excluded.career_url,
             search_url_template=excluded.search_url_template,
             status=CASE WHEN career_site_registry.status='failing' THEN 'failing' ELSE 'verified' END,
             supports_detail=1, country_code='CN', updated_at=excluded.updated_at""",
        verified_rows,
    )
    candidate_rows = [
        (name, career_url, source_name, source_url, now, now)
        for name, (career_url, source_name, source_url) in DOMESTIC_CAREER_SITE_CANDIDATES.items()
    ]
    conn.executemany(
        """INSERT INTO career_site_registry
           (company_name, career_url, search_url_template, status, supports_detail,
            country_code, source_name, source_url, success_count, failure_count, created_at, updated_at)
           VALUES (?, ?, NULL, 'candidate', 0, 'CN', ?, ?, 0, 0, ?, ?)
           ON CONFLICT(company_name) DO UPDATE SET
             source_name=COALESCE(career_site_registry.source_name, excluded.source_name),
             source_url=COALESCE(career_site_registry.source_url, excluded.source_url),
             country_code='CN', updated_at=excluded.updated_at""",
        candidate_rows,
    )
