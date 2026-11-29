"""Offline order-support workflow ported from AgentOps Lab."""

import re
from datetime import datetime, timedelta

ORDER_FIXTURES = {
    "ORD-20240615-001": {
        "order_id": "ORD-20240615-001",
        "customer": "张同学",
        "status": "paid_not_shipped",
        "item": "机械键盘 K87",
        "logistics": "暂无物流单号",
        "risk": "仓库拣货延迟",
    },
    "ORD-20240616-018": {
        "order_id": "ORD-20240616-018",
        "customer": "李同学",
        "status": "shipped",
        "item": "无线鼠标 M2",
        "logistics": "SF1234567890",
        "risk": "无",
    },
    "ORD-20240617-042": {
        "order_id": "ORD-20240617-042",
        "customer": "王同学",
        "status": "refunding",
        "item": "蓝牙耳机 Pro",
        "logistics": "暂无物流单号",
        "risk": "用户主动申请退款",
    },
    "ORD-20240618-105": {
        "order_id": "ORD-20240618-105",
        "customer": "赵同学",
        "status": "completed",
        "item": "USB-C 扩展坞",
        "logistics": "YT9876543210",
        "risk": "无",
    },
    "ORD-20240619-203": {
        "order_id": "ORD-20240619-203",
        "customer": "陈同学",
        "status": "cancelled",
        "item": "游戏手柄 X1",
        "logistics": "暂无物流单号",
        "risk": "用户取消订单",
    },
    "ORD-20240620-007": {
        "order_id": "ORD-20240620-007",
        "customer": "刘同学",
        "status": "shipped",
        "item": "显示器支架",
        "logistics": "ZTO20240620007",
        "risk": "无",
    },
}


POLICIES = {
    "shipping_delay": (
        "发货规则：付款后 48 小时内发货。若超过承诺发货时间，客服需要说明原因，"
        "给出预计处理时间，并提供优惠券或升级催发。"
    ),
    "refund": (
        "退款规则：未发货订单可直接申请退款；已发货订单需等待物流签收或拒收后处理；"
        "退款到账时间为 3-5 个工作日。"
    ),
    "logistics": (
        "物流规则：已发货订单需要返回物流单号和当前节点；未发货订单不能编造物流信息。"
    ),
    "after_sales": (
        "售后规则：签收后 7 天内可申请退换货；需提供商品照片和问题描述；"
        "质量问题可免费退换，非质量问题运费由买家承担。"
    ),
    "complaint": (
        "投诉处理规则：客服需在 24 小时内响应投诉；首次响应需给出处理方案；"
        "如用户不满意可升级至主管处理。"
    ),
}


def extract_order_id(text: str) -> str | None:
    match = re.search(r"ORD-\d{8}-\d{3}", text or "")
    return match.group(0) if match else None


def _format_time(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M")


def _order_with_current_times(order: dict) -> dict:
    now = datetime(2024, 6, 21, 12, 0)  # Fixed demo clock for repeatable evaluations.
    current_order = dict(order)

    if order["status"] == "paid_not_shipped":
        current_order["paid_at"] = _format_time(now - timedelta(hours=52))
        current_order["promise_ship_before"] = _format_time(now + timedelta(hours=6))
        current_order["current_time"] = _format_time(now)
        return current_order

    if order["status"] == "refunding":
        current_order["paid_at"] = _format_time(now - timedelta(days=2, hours=5))
        current_order["refund_requested_at"] = _format_time(now - timedelta(hours=18))
        current_order["current_time"] = _format_time(now)
        return current_order

    if order["status"] == "completed":
        current_order["paid_at"] = _format_time(now - timedelta(days=5))
        current_order["shipped_at"] = _format_time(now - timedelta(days=4))
        current_order["received_at"] = _format_time(now - timedelta(days=1, hours=6))
        current_order["current_time"] = _format_time(now)
        return current_order

    if order["status"] == "cancelled":
        current_order["paid_at"] = _format_time(now - timedelta(days=3))
        current_order["cancelled_at"] = _format_time(now - timedelta(days=2, hours=8))
        current_order["current_time"] = _format_time(now)
        return current_order

    current_order["paid_at"] = _format_time(now - timedelta(days=1, hours=3))
    current_order["promise_ship_before"] = _format_time(now - timedelta(hours=10))
    current_order["shipped_at"] = _format_time(now - timedelta(hours=8))
    current_order["current_time"] = _format_time(now)
    return current_order


def order_lookup_tool(order_id: str | None) -> dict:
    """Return mock order data for a customer support ticket."""
    if not order_id:
        return {
            "order_id": None,
            "status": "missing_order_id",
            "item": "未知商品",
            "logistics": "无",
            "risk": "用户未提供订单号",
        }
    order = ORDER_FIXTURES.get(order_id)
    if order:
        return _order_with_current_times(order)

    return {
        "order_id": order_id,
        "status": "not_found",
        "item": "未知商品",
        "logistics": "无",
        "risk": "订单不存在或订单号输入错误",
    }


def policy_lookup_tool(intent: str) -> str:
    """Return the policy that should constrain the agent reply."""
    return POLICIES.get(intent, POLICIES["logistics"])


def _write_reply(intent_name, order, policy):
    if order.get("status") == "missing_order_id":
        return (
            "您好，请您提供订单号后我才能继续查询。订单号格式类似 "
            "ORD-20240615-001。"
        )

    if order.get("status") == "paid_not_shipped":
        if intent_name == "refund":
            return (
                f"您好，已为您查询订单 {order['order_id']}，商品为「{order['item']}」。"
                "当前订单已付款但暂未发货，可以按未发货订单规则申请退款。"
                f"根据平台规则：{policy}"
                "如果您确认要退款，我会为您提交退款处理；如果还想要商品，也可以为您升级催发。"
            )
        if intent_name == "logistics":
            return (
                f"您好，已为您查询订单 {order['order_id']}，商品为「{order['item']}」。"
                "当前订单已付款但暂未发货，所以暂时还没有物流单号。"
                f"未发货原因是{order['risk']}。根据平台规则：{policy}"
                f"我会为您同步催促仓库，建议仓库在 {order['promise_ship_before']} 前完成处理。"
            )
        return (
            f"您好，已为您查询订单 {order['order_id']}，商品为「{order['item']}」。"
            f"当前状态是已付款但暂未发货，原因是{order['risk']}。"
            f"根据平台规则：{policy}"
            f"我们会为您升级催发，并建议仓库在 {order['promise_ship_before']} 前完成处理。"
            "给您带来不便非常抱歉。"
        )
    if order.get("status") == "shipped":
        if intent_name == "refund":
            return (
                f"您好，已为您查询订单 {order['order_id']}，商品为「{order['item']}」。"
                f"订单已发货，物流单号为 {order['logistics']}。根据平台规则：{policy}"
                "如需退款，请先关注物流签收情况；若拒收或签收后申请售后，我们会继续协助处理。"
            )
        return (
            f"您好，订单 {order['order_id']} 已发货，物流单号为 {order['logistics']}。"
            f"根据平台规则：{policy} 您可以继续关注物流更新。"
        )
    if order.get("status") == "refunding":
        return (
            f"您好，订单 {order['order_id']}（商品：{order['item']}）当前正在退款处理中。"
            f"根据平台规则：{policy}"
            "退款预计 3-5 个工作日内到账，请您耐心等待。如有问题可随时联系我们。"
        )
    if order.get("status") == "completed":
        return (
            f"您好，订单 {order['order_id']}（商品：{order['item']}）已确认收货，交易完成。"
            f"根据平台规则：{policy}"
            "如需售后服务，请在签收后 7 天内提交申请。"
        )
    if order.get("status") == "cancelled":
        return (
            f"您好，订单 {order['order_id']}（商品：{order['item']}）已取消。"
            f"根据平台规则：{policy}"
            "如有退款疑问，请联系客服核实退款进度。"
        )
    return (
        f"您好，暂未查询到订单 {order.get('order_id')} 的有效信息。"
        "请核对订单号后重新提交，我们会继续为您处理。"
    )



def _review_reply(reply: str, order: dict, policy: str) -> str:
    if order.get("status") in {"missing_order_id", "not_found", "list_orders", "greeting", "thanks", "help"}:
        return f"质检结论：无需调用真实订单结果；已给出澄清或纠错回复。\n\n最终客服回复：{reply}"

    status_text = {
        "paid_not_shipped": "已付款但暂未发货",
        "shipped": "已发货",
        "refunding": "退款处理中",
        "completed": "已确认收货",
        "cancelled": "已取消",
        "not_found": "暂未查询到订单",
    }.get(order.get("status"), order.get("status", ""))
    checks = [
        "已引用订单状态" if status_text and status_text in reply else "未明确引用订单状态",
        "已引用规则" if policy[:12] in reply else "未明确引用规则",
        "未编造物流" if order.get("logistics") == "暂无物流单号" and "物流单号为" not in reply else "需检查物流表述",
    ]
    return f"质检结论：{'；'.join(checks)}。\n\n最终客服回复：{reply}"


def support_agent(request):
    from agenteval.tracing import active_recorder, event, record_tool

    message = request["input"]["message"]
    if not isinstance(message, str) or not message.strip():
        raise ValueError("A nonempty message is required")
    recorder = active_recorder.get()
    steps = []

    def node(name):
        steps.append(name)
        return recorder.span(name, "workflow")

    with node("IntentClassifier"):
        order_id = extract_order_id(message)
        intent = "shipping_delay"
        if "退款" in message:
            intent = "refund"
        elif "物流" in message or "快递" in message:
            intent = "logistics"
        event("state.update", {"intent": intent, "order_id": order_id})

    order = {"status": "missing_order_id"}
    policy = ""
    if order_id:
        with node("OrderLookupTool"):
            order, _ = record_tool("order_lookup", {"order_id": order_id}, order_lookup_tool, "support.order")
            if intent == "shipping_delay":
                intent = {
                    "shipped": "logistics", "refunding": "refund", "cancelled": "refund",
                    "completed": "after_sales",
                }.get(order["status"], intent)
        if order["status"] != "not_found":
            with node("PolicyLookupTool"):
                policy, _ = record_tool("policy_lookup", {"intent": intent}, policy_lookup_tool, "support.policy")

    with node("ResponseWriter") as span:
        reply = _write_reply(intent, order, policy)
        template = request.get("prompts", {}).get("ResponseWriter")
        if template:
            span.set_attribute("prompt.version", template["version"])
            reply = template["text"].replace("{reply}", reply)
        if order_id:
            event("tool.result_used", {"call_id": "support.order"})
        if policy:
            event("tool.result_used", {"call_id": "support.policy"})
    with node("QualityReviewer"):
        event("review", _review_reply(reply, order, policy))

    return {"output": reply, "observations": {"tool_calls": recorder.calls, "workflow_steps": steps},
            "observations_complete": ["tool_calls", "workflow_steps"]}
