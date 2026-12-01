"""Schema bootstrap and explicitly requested original demonstration content."""

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from .common import DEFAULT_SETTINGS
from .config import ROOT
from .db import SessionLocal
from .models import Category, SiteSetting

TOPICS = {
    "C++ 开发": [
        "C++ 基础语法",
        "面向对象",
        "指针与引用",
        "内存管理",
        "RAII",
        "智能指针",
        "STL",
        "模板与泛型",
        "多线程与并发",
        "C++11/14/17/20/23",
        "编译与链接",
        "CMake",
        "调试与性能优化",
    ],
    "Linux 系统开发": [
        "Linux 基础",
        "Shell",
        "文件系统",
        "进程管理",
        "线程管理",
        "IPC",
        "系统调用",
        "信号",
        "I/O 模型",
        "epoll",
        "Linux 网络编程",
        "调试与性能分析",
    ],
    "计算机网络": [
        "OSI 与 TCP/IP",
        "TCP 与 UDP",
        "HTTP",
        "HTTPS",
        "TLS",
        "DNS",
        "Socket",
        "拥塞控制",
        "流量控制",
        "网络协议",
        "网络故障排查",
    ],
    "操作系统": [
        "进程与线程",
        "调度算法",
        "虚拟内存",
        "分页与分段",
        "锁与同步",
        "死锁",
        "文件系统",
        "内核态与用户态",
        "I/O",
        "缓存与内存模型",
    ],
    "数据结构与算法": [
        "数组",
        "链表",
        "栈与队列",
        "哈希表",
        "树",
        "图",
        "排序",
        "二分查找",
        "递归与回溯",
        "动态规划",
        "贪心算法",
        "时间与空间复杂度",
    ],
    "ROS2 与机器人": [
        "ROS2 基础",
        "Node",
        "Topic",
        "Service",
        "Action",
        "DDS",
        "QoS",
        "TF2",
        "Launch",
        "colcon",
        "ament",
        "URDF",
        "Gazebo",
        "RViz",
        "机器人通信",
        "生命周期节点",
    ],
    "大模型与 AI Agent": [
        "Transformer",
        "LLM 基础",
        "RAG",
        "Embedding",
        "向量检索",
        "Function Calling",
        "Agent",
        "MCP",
        "模型推理",
        "模型部署",
        "上下文管理",
        "多智能体协作",
    ],
    "嵌入式开发": [
        "MCU",
        "ARM",
        "中断",
        "寄存器",
        "RTOS",
        "FreeRTOS",
        "UART",
        "SPI",
        "I2C",
        "CAN",
        "DMA",
        "驱动开发",
        "嵌入式调试",
        "内存与实时性",
    ],
}


def seed_defaults(db):
    if not db.get(SiteSetting, "site"):
        db.add(SiteSetting(key="site", value=dict(DEFAULT_SETTINGS)))
    if not db.scalar(select(Category.id).limit(1)):
        for i, (name, topics) in enumerate(TOPICS.items()):
            root = Category(name=name, sort_order=i)
            db.add(root)
            db.flush()
            for j, topic in enumerate(topics):
                db.add(Category(name=topic, parent_id=root.id, sort_order=j))
    db.commit()


def initialize_database():
    from .backup import SCHEMA_VERSION, recover_interrupted_restore, snapshot_before_upgrade
    from .config import BACKUP_DIR, DB_PATH
    from .db import engine

    recover_interrupted_restore()
    if engine.dialect.name == "sqlite" and engine.url.database not in (None, "", ":memory:"):
        snapshot_before_upgrade(DB_PATH, BACKUP_DIR, SCHEMA_VERSION)
    config = Config(str(ROOT / "backend/alembic.ini"))
    command.upgrade(config, "head")
    with SessionLocal() as db:
        seed_defaults(db)


def seed_demo(db):
    """Original examples only; invoked by the administrator, never fabricated history."""
    from .content import create_content
    from .models import Content, Plan, Task
    from .schemas import ContentIn

    existing = db.scalar(select(Content).where(Content.extra["demo"].as_boolean().is_(True)))
    if existing:
        return {"created": 0, "message": "演示内容已存在"}
    categories = {c.name: c.id for c in db.scalars(select(Category).where(Category.parent_id.is_(None)))}
    entries = [
        {
            "kind": "article",
            "title": "演示 · 建立自己的知识循环",
            "body": "# 从记录到理解\n\n这是一篇可删除的原创演示文章。\n\n把学习拆成三个动作：**记录问题、主动回忆、定期复盘**。每篇笔记都应该留下一个能够验证理解的问题。\n\n## 一次学习的闭环\n\n```mermaid\nflowchart TD\n  A[发现问题] --> B[写下理解]\n  B --> C[主动回忆]\n  C --> D[修正笔记]\n  D --> A\n```\n\n## 保持可持续\n\n| 动作 | 目的 |\n| --- | --- |\n| 记录来源 | 以后可以追溯 |\n| 自己解释 | 检验是否理解 |\n| 间隔复习 | 发现遗忘 |\n\n每次学习之后，让一小部分知识成为自己的能力。",
            "visibility": "public",
            "status": "published",
            "tags": ["学习方法", "知识管理"],
        },
        {
            "kind": "note",
            "title": "演示 · C++ 资源管理与 RAII",
            "body": '# RAII\n\n把资源的生命周期绑定到对象的生命周期。构造时获取资源，析构时释放资源。\n\n```cpp\nvoid read_file() {\n    std::ifstream input("notes.txt");\n    // 离开作用域时自动关闭文件。\n}\n```\n\n## 我的检查清单\n\n- [ ] 资源是否有明确所有者？\n- [ ] 异常发生时能否正确释放？\n- [ ] 是否可以避免裸指针所有权？\n\n这是一条可编辑的原创演示笔记。',
            "category_id": categories.get("C++ 开发"),
            "tags": ["C++", "RAII"],
            "visibility": "public",
            "status": "published",
        },
        {
            "kind": "question",
            "title": "什么是 RAII？它解决了什么问题？",
            "body": "请从资源生命周期和异常安全两个角度说明 RAII。",
            "answer": "RAII（Resource Acquisition Is Initialization）把资源的所有权交给对象：构造时获取，析构时释放。作用域结束或异常栈展开时，析构函数自动执行，从而减少资源泄漏。",
            "oral_answer": "我会用对象管理资源，把获取和释放放在构造与析构里。这样即使中间发生异常，退出作用域也能释放资源。",
            "followups": "1. 析构函数为什么通常不应该抛异常？\n2. unique_ptr 和 shared_ptr 的所有权有何不同？",
            "category_id": categories.get("C++ 开发"),
            "tags": ["C++", "RAII"],
            "difficulty": "easy",
        },
        {
            "kind": "question",
            "title": "TCP 三次握手分别确认了什么？",
            "body": "用自己的话解释连接建立时每次报文的目的。",
            "answer": "三次握手让双方交换初始序号，并确认双向发送和接收能力。第三次确认使服务端知道客户端收到了服务端的初始序号。",
            "category_id": categories.get("计算机网络"),
            "tags": ["TCP", "网络"],
            "difficulty": "medium",
        },
        {
            "kind": "question",
            "title": "进程和线程有什么区别？",
            "answer": "进程是资源分配与隔离的基本单位；线程是CPU调度的执行实体。同一进程内的线程共享地址空间等资源，但各自有栈与寄存器上下文。",
            "category_id": categories.get("操作系统"),
            "tags": ["进程", "线程"],
        },
        {
            "kind": "algorithm",
            "title": "演示 · 二分查找的边界思考",
            "body": "# 二分查找\n\n先确定区间定义，再保持循环不变量。\n\n对左闭右开区间 `[left, right)`，当 `left == right` 时结束。",
            "tags": ["二分查找", "C++"],
            "extra": {
                "problem_url": "",
                "time_complexity": "O(log n)",
                "space_complexity": "O(1)",
                "solutions": [
                    {
                        "title": "左闭右开区间",
                        "language": "cpp",
                        "code": "int lower_bound(const vector<int>& a, int target) {\n  int l = 0, r = a.size();\n  while (l < r) {\n    int m = l + (r - l) / 2;\n    if (a[m] < target) l = m + 1;\n    else r = m;\n  }\n  return l;\n}",
                    }
                ],
                "insights": "空数组、重复值与目标在边界外都要考虑。",
            },
        },
        {
            "kind": "project",
            "title": "演示 · 个人知识工作台",
            "body": "# 个人知识工作台\n\n一个把笔记、主动回忆与学习计划连接起来的本地项目示例。\n\n这只是用于展示项目卡片的演示内容，不代表个人已取得的经历或成果。",
            "visibility": "public",
            "status": "published",
            "tags": ["React", "Python", "SQLite"],
            "extra": {
                "summary": "把零散记录整理为可复习、可追溯的知识。",
                "tech_stack": ["React", "FastAPI", "SQLite"],
                "project_status": "进行中",
                "github_url": "",
            },
        },
    ]
    for entry in entries:
        entry["extra"] = {**entry.get("extra", {}), "demo": True}
        create_content(db, ContentIn.model_validate(entry), reason="demo")
    goal = Plan(
        title="演示 · C++ 与系统基础复习", kind="long", body="可删除的示例目标：复习基础概念并记录项目实践。"
    )
    db.add(goal)
    db.flush()
    db.add(Task(title="演示 · 用自己的话解释 RAII", plan_id=goal.id, category_id=categories.get("C++ 开发")))
    db.add(Task(title="演示 · 整理一次学习笔记", plan_id=goal.id))
    db.commit()
    return {"created": len(entries), "message": "已创建可编辑、可删除的原创演示内容；未伪造学习历史"}
