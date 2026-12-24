"""Public recruitment tenants. A working listing does not imply an open application."""
from urllib.parse import urlsplit

AI_ROLES = ["AI Agent开发", "大模型应用开发", "AI测试开发"]
AI_ALIASES = ["智能体开发", "LLM应用工程师", "RAG开发", "AI评测", "模型测试开发", "AI应用工程师"]
SECTORS = {
    "具身智能": [
        "智元机器人", "它石智航", "自变量机器人", "原力灵机", "仙工智能", "宇树科技",
        "傅利叶智能", "启元机器人", "千寻智能", "Momenta", "小马智行", "普渡机器人",
        "星猿哲科技",
    ],
    "医疗器械": [
        "联影医疗", "迈瑞医疗", "巨鲨医疗", "联影智能",
    ],
    "制造业": [
        "蔚来", "小鹏汽车", "联宝科技", "新芯股份", "零一汽车", "美的集团",
        "博世", "安克创新", "英科再生", "国民技术", "普源精电", "影石Insta360",
        "追觅科技", "蓝箭航天",
    ],
    "跨行业AI应用": [
        "商汤科技", "中科创达", "回响科技", "合合信息", "面壁智能", "智慧芽",
        "思必驰", "北京电子数智", "零一万物", "万兴科技", "唯科之家", "神州数码",
        "懂车帝", "水滴", "深圳艾麦",
    ],
}
INTERNSHIP_PORTALS = {
    "智元机器人": "https://agirobot.jobs.feishu.cn/internrecruitment/position",
    "蔚来": "https://nio.jobs.feishu.cn/intern/position",
}
PORTALS = {
    "智元机器人": "https://agirobot.jobs.feishu.cn/campusrecruitment/position",
    "它石智航": "https://tarsrobot.jobs.feishu.cn/021343/position",
    "自变量机器人": "https://x2-robot.jobs.feishu.cn/912130/position",
    "原力灵机": "https://dexmal-inc.jobs.feishu.cn/285572/position",
    "仙工智能": "https://seer-group.jobs.feishu.cn/campus/position",
    "蔚来": "https://nio.jobs.feishu.cn/campus/position",
    "小鹏汽车": "https://xiaopeng.jobs.feishu.cn/campus/position",
    "零一汽车": "https://zeron.jobs.feishu.cn/campus/position",
    "联影医疗": "https://united-imaging.zhiye.com/campus/jobs",
    "迈瑞医疗": "https://mindray.zhiye.com/campus/jobs",
    "巨鲨医疗": "https://jusha.zhiye.com/campus/jobs",
    "联宝科技": "https://lcfc.zhiye.com/campus/jobs",
    "新芯股份": "https://whxmc.zhiye.com/campus/jobs",
    "启元机器人": "https://primebot.jobs.feishu.cn/campusrecruitment/position",
    "千寻智能": "https://nwd4iy9rd2s.jobs.feishu.cn/campusofSpiritAI/position",
    "Momenta": "https://momenta.jobs.feishu.cn/campus/position",
    "安克创新": "https://anker-in.jobs.feishu.cn/campushirecn/position",
    "英科再生": "https://global-intco.jobs.feishu.cn/251907/position",
    "国民技术": "https://nsingtech.jobs.feishu.cn/campus/position",
    "普源精电": "https://rigolportal.jobs.feishu.cn/campus/position",
    "商汤科技": "https://sensetime.jobs.feishu.cn/edu/position",
    "中科创达": "https://thundersoft.jobs.feishu.cn/campus/position",
    "回响科技": "https://echotech.jobs.feishu.cn/xiaozhao/position",
    "合合信息": "https://intsig.zhiye.com/campus/jobs",
    "面壁智能": "https://modelbest.jobs.feishu.cn/campus/position",
    "智慧芽": "https://zhihuiya.zhiye.com/campus/jobs",
    "思必驰": "https://aispeech.zhiye.com/campus/jobs",
    "北京电子数智": "https://caz6yhvgk5z.jobs.feishu.cn/bedi/position",
    "零一万物": "https://01ai.jobs.feishu.cn/index/position",
    "万兴科技": "https://wondersharecampus.zhiye.com/campus/jobs",
    "唯科之家": "https://weikezhijia.jobs.feishu.cn/952383/position",
    "神州数码": "https://digitalchina.zhiye.com/campus/jobs",
    "懂车帝": "https://dcar.jobs.feishu.cn/campus/position",
    "水滴": "https://wdh.jobs.feishu.cn/345030/position",
    "深圳艾麦": "https://j1szxceol43.jobs.feishu.cn/652950/position",
}
PORTAL_COMPANY = {urlsplit(url).hostname: name for name, url in PORTALS.items()}
ENTRY_HOSTS = {"www.agibot.com.cn": "智元机器人", "www.united-imaging.com": "联影医疗",
               "www.xiaopeng.com": "小鹏汽车", "www.mindray.com": "迈瑞医疗"}
EXTRA_SITES = {
    "小马智行": "https://ponyai.jobs.feishu.cn/ponycampus/position",
    "普渡机器人": "https://pudutech.zhiye.com/campus/jobs",
    "星猿哲科技": "https://xyzrobotics.jobs.feishu.cn/2026/position",
    "影石Insta360": "https://arashivision.jobs.feishu.cn/campus/position",
    "追觅科技": "https://dreame.zhiye.com/campus/jobs",
    "蓝箭航天": "https://uq1h428xyc.jobs.feishu.cn/522146/position",
    "傅利叶智能": "https://fftai.com/en/fourier/join",
    "联影智能": "https://www.uii-ai.com/recruitment.html",
    "博世": "https://careers.smartrecruiters.com/BoschGroup",
}


def selected_sectors(target):
    return [s for s in SECTORS if s in target.industries or s in target.company_preferences]


def sector_candidates(target):
    labels = selected_sectors(target)
    # Interleave the sectors before applying the caller's budget.
    return [
        {"name": name, "aliases": [], "fit_reason": f"{label}企业，按求职方向核对招聘岗位。",
         "fit_score": 90 - index, "career_url": PORTALS.get(name)}
        for index in range(max((len(SECTORS[s]) for s in labels), default=0))
        for label in labels for name in SECTORS[label][index:index + 1]
    ]
