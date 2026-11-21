"""Versioned, idempotent demo definitions; all require explicit confirmation."""

from backend.app.schemas.fsm import FSMDocument


def demo_models() -> dict[str, FSMDocument]:
    def state(identifier: str, label: str, kind: str = "normal") -> dict:
        return {"id": identifier, "label": label, "type": kind, "description": label}

    def event(identifier: str, label: str) -> dict:
        return {"id": identifier, "label": label}

    def edge(source: str, event_id: str, target: str, note: str = "") -> dict:
        return {"source": source, "event": event_id, "target": target, "condition_note": note}

    def ambiguity(question: str, assumption: str, options: list[str]) -> list[dict]:
        return [
            {
                "id": "amb_1",
                "quote": "演示案例的边界条件",
                "question": question,
                "options": options,
                "default_assumption": assumption,
            }
        ]

    definitions = {
        "login_lock": {
            "scene_name": "登录锁定",
            "summary": "连续三次密码错误后锁定，此前正确可登录。",
            "initial_state": "idle",
            "states": [
                state("idle", "未登录", "initial"),
                state("fail_1", "失败一次"),
                state("fail_2", "失败两次"),
                state("locked", "已锁定", "terminal"),
                state("logged_in", "已登录", "terminal"),
            ],
            "events": [event("pwd_wrong", "密码错误"), event("pwd_correct", "密码正确")],
            "transitions": [
                edge("idle", "pwd_wrong", "fail_1"),
                edge("fail_1", "pwd_wrong", "fail_2"),
                edge("fail_2", "pwd_wrong", "locked"),
            ]
            + [edge(source, "pwd_correct", "logged_in") for source in ("idle", "fail_1", "fail_2")],
            "ambiguities": ambiguity(
                "锁定后是否允许解锁？", "当前流程中锁定为终态。", ["保持锁定终态", "增加管理员解锁"]
            ),
        },
        "smart_door": {
            "scene_name": "智能门禁",
            "summary": "有效刷卡开门，关门重新上锁，非法闯入报警。",
            "initial_state": "locked",
            "states": [
                state("locked", "已上锁", "initial"),
                state("unlocked", "已解锁"),
                state("open", "门已打开"),
                state("alarm", "报警中"),
            ],
            "events": [
                event("valid_card", "有效刷卡"),
                event("open_door", "开门"),
                event("close_door", "关门"),
                event("forced_entry", "强行闯入"),
                event("admin_reset", "管理员复位"),
            ],
            "transitions": [
                edge("locked", "valid_card", "unlocked"),
                edge("unlocked", "open_door", "open"),
                edge("open", "close_door", "locked"),
                edge("locked", "forced_entry", "alarm"),
                edge("alarm", "admin_reset", "locked"),
            ],
            "ambiguities": ambiguity(
                "解锁后长时间未开门如何处理？",
                "当前案例未定义自动超时上锁。",
                ["保留等待状态", "增加超时上锁事件"],
            ),
        },
        "traffic_light": {
            "scene_name": "交通信号灯",
            "summary": "定时事件驱动红、绿、黄灯循环。",
            "initial_state": "red",
            "states": [
                state("red", "红灯", "initial"),
                state("green", "绿灯"),
                state("yellow", "黄灯"),
            ],
            "events": [event("timer_tick", "计时结束")],
            "transitions": [
                edge("red", "timer_tick", "green"),
                edge("green", "timer_tick", "yellow"),
                edge("yellow", "timer_tick", "red"),
            ],
            "ambiguities": ambiguity(
                "系统启动时亮什么灯？", "默认红灯启动。", ["默认红灯启动", "默认绿灯启动"]
            ),
        },
    }
    return {
        key: FSMDocument.model_validate({"is_valid_input": True, "rejection_reason": None, **value})
        for key, value in definitions.items()
    }
