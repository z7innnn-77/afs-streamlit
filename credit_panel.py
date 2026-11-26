"""Streamlit view for the separate AFS paper credit account."""

from html import escape

import streamlit as st

from credit_automation import ACTORS, INTERVAL, AutomatedCredit
from credit_trading import (ACTIONS, COLLATERAL_RATE, FINANCE_BUY, FINANCE_SELL,
                            LIMIT_ORDER, LOAN_RATE, MARKET_ORDER, SHORT_COVER, SHORT_SELL, CreditAccount)


@st.fragment
def render_credit_panel():
    world = st.session_state.exchange
    if not hasattr(world, "credit_account"):
        world.credit_account = CreditAccount()
    account = world.credit_account
    previous_account, default_count, trade_count = st.session_state.get("afs_credit_activity_seen", (None, 0, 0))
    if previous_account is not account:
        default_count = len(account.defaults)
        trade_count = len(account.trades)
    st.caption("獨立模擬信用帳戶 · 成交流量計入下一筆行情")
    with st.expander("玩家信用資金"):
        show_capital(account, world.timestamp[:10], "player")
    with st.expander("信用交易規則"):
        st.write(f"融資買進借款 {LOAN_RATE:.0%}，賣出時按股數償還。"
                 f"融券放空需先留 {COLLATERAL_RATE:.0%} 保證金，賣出淨款也會鎖定，回補後按股數結算。")
        st.caption("模擬會計收手續費及賣出稅。本版未計息、借券費及強制平倉。")
        st.caption("平倉若出現交割缺口，第二個模擬交易日首筆報價時仍未補足，就會記錄違約交割。")

    symbols = [symbol for symbol, market in world.markets.items()
               if market.stock.active and market.stock.tradable or symbol in account.long_positions or symbol in account.short_positions]
    symbol = st.selectbox("信用交易標的", symbols, key="afs_credit_symbol",
                          format_func=lambda code: f"{world.markets[code].stock.code or code} · {world.markets[code].stock.name}")
    market = world.markets[symbol]
    if market.quotes:
        st.caption(f"目前模擬報價 {market.price:,.2f} 元 · {world.timestamp}")
    else:
        st.info("請先按一次「下一筆報價」以開啟信用交易。")
    order_type = st.selectbox("信用委託類型", (MARKET_ORDER, LIMIT_ORDER), key="afs_credit_order_type")
    if order_type == LIMIT_ORDER:
        lower, upper = market.next_limits
        valid_day = world.next_timestamp[:10]
        st.caption(f"{valid_day} 限價範圍 {lower:,.2f}～{upper:,.2f} 元。"
                   "下一筆報價起，買單低於或等於限價、賣單高於或等於限價時按報價成交，未成交於收盤到期。")
    else:
        st.caption("市價單按目前模擬報價立即成交。")
    with st.form("afs_credit_trade"):
        action = st.selectbox("信用交易方式", ACTIONS, key="afs_credit_action",
                              format_func=lambda item: "融資買進（做多）" if item == FINANCE_BUY else item)
        quantity = st.number_input("信用交易股數", min_value=1, value=10, step=1, key="afs_credit_shares")
        if order_type == LIMIT_ORDER:
            limit_price = st.number_input("信用限價（元）", min_value=0.01, value=None, step=0.01,
                                          format="%.2f", key=f"afs_credit_limit_{symbol}")
        submit = st.form_submit_button("確認信用交易", type="primary",
                                       disabled=not market.quotes or getattr(world.player, 'settlement_locked', False))
    if submit:
        try:
            if order_type == LIMIT_ORDER:
                order = account.place_limit(market, action, quantity, limit_price, world.timestamp, valid_day)
                st.success(f"已送出信用限價單 #{order.ident}。")
            else:
                account.trade(market, action, quantity, world.timestamp)
        except ValueError as error:
            st.error(str(error))

    if len(account.trades) > trade_count:
        trade = account.trades[-1]
        pnl = trade["已實現損益"]
        detail = f'{trade["操作"]} · {trade["代號"]} · {trade["股數"]:,} 股 × {trade["成交價"]:,.2f} 元'
        if trade["操作"] in (FINANCE_SELL, SHORT_COVER) and pnl:
            kind = "profit" if pnl > 0 else "loss"
            credit_effect(kind, f"平倉{'獲利' if pnl > 0 else '虧損'} {pnl:+,.2f} 元", detail)
        else:
            credit_effect("fill", "信用交易成交", detail)

    show_credit_orders(account, world.markets)
    show_settlement(account, world.timestamp[:10])
    for event in account.defaults[default_count:]:
        amount = event["違約金額"]
        credit_effect("default", "違約交割", f"逾期未補 · {amount:,.2f} 元 · {event['日期']}")
        st.toast(f"信用帳戶違約交割 · {amount:,.2f} 元", icon=":material/warning:")
    st.session_state.afs_credit_activity_seen = account, len(account.defaults), len(account.trades)
    equity, positions = account.portfolio(world.markets)
    cash, value, realized = st.columns(3)
    available_cash = account.available_cash
    cash.metric("信用帳戶可用現金", f"{available_cash:,.2f} 元")
    if available_cash != account.cash:
        cash.caption(f"限價委託已預留 {account.cash - available_cash:,.2f} 元")
    value.metric("信用帳戶淨值", f"{equity:,.2f} 元")
    realized.metric("信用交易已實現損益", f"{account.realized:+,.2f} 元")
    if market.quotes:
        long_shares = account.shares_for_budget(market, FINANCE_BUY, available_cash)
        short_shares = account.shares_for_budget(market, SHORT_SELL, available_cash)
        st.caption(f"按目前報價估算，市價可融資 {long_shares:,} 股或放空 {short_shares:,} 股。")
    st.subheader("未平倉部位")
    if positions:
        st.dataframe(positions, hide_index=True, alt="信用交易的未平倉部位")
    else:
        st.caption("目前沒有融資或融券部位。")
    if account.trades:
        st.subheader("信用交易紀錄")
        st.dataframe(list(reversed(account.trades)), hide_index=True, alt="信用交易的模擬成交")
    show_automatic_credit(world, symbols, symbol)


def show_credit_orders(account, markets):
    if not account.orders:
        return
    st.subheader("信用限價委託")
    pending = {order.ident: order for order in account.pending_orders}
    if pending:
        def order_label(ident):
            order = pending[ident]
            code = markets[order.symbol].stock.code or order.symbol
            return f"#{ident} · {code} · {order.action} · {order.shares:,} 股 × {order.limit_price:,.2f} 元"

        def cancel_selected():
            ident = st.session_state.afs_credit_cancel_order
            try:
                account.cancel_order(ident)
            except ValueError as error:
                st.error(str(error))

        with st.form("afs_credit_cancel"):
            st.selectbox("選擇要撤銷的信用委託", pending, key="afs_credit_cancel_order", format_func=order_label)
            st.form_submit_button("撤銷信用委託", on_click=cancel_selected)
    rows = [{"單號": order.ident, "提交時間": order.submitted_at, "有效交易日": order.valid_day,
             "代號": markets[order.symbol].stock.code or order.symbol, "操作": order.action,
             "股數": order.shares, "限價": order.limit_price, "狀態": order.status, "備註": order.reason}
            for order in reversed(account.orders)]
    st.dataframe(rows, hide_index=True, alt="信用限價委託與狀態")


def credit_effect(kind, title, detail):
    icons = {"fill": "✓", "profit": "↗", "loss": "↘", "default": "!"}
    role = "alert" if kind == "default" else "status"
    st.html(f"""<div class="afs-credit-effect afs-credit-effect--{kind}" role="{role}">
      <span class="afs-credit-effect-icon" aria-hidden="true">{icons[kind]}</span>
      <div><strong>{escape(title)}</strong><span>{escape(detail)}</span></div>
    </div>""")


def show_settlement(account, day):
    account.update_settlement(day)
    if account.settlement:
        status = account.settlement["狀態"]
        due = account.settlement["應補日"]
        st.warning(f"{status} · 交割缺口 {-account.cash:,.2f} 元 · 應補日 {due}")
        with st.form("afs_credit_settlement"):
            amount = st.number_input("補繳金額（元）", min_value=1, value=1000, step=1)
            if st.form_submit_button("補繳交割款"):
                paid = account.pay_settlement(amount, day)
                if account.settlement:
                    st.info(f"已補繳 {paid:,.2f} 元，剩餘缺口 {-account.cash:,.2f} 元。")
                else:
                    st.success(f"已補繳 {paid:,.2f} 元，交割缺口已結清。")
    if account.defaults:
        with st.expander("違約交割紀錄"):
            st.dataframe(account.defaults, hide_index=True, alt="歷次模擬違約交割金額")


def show_capital(account, day, key):
    with st.form(f"afs_credit_capital_{key}"):
        amount = st.number_input("投入信用資金（元）", min_value=0, value=int(account.capital), step=10000,
                                 key=f"afs_credit_capital_value_{key}")
        if st.form_submit_button("套用信用資金"):
            try:
                account.set_capital(amount, day)
            except ValueError as error:
                st.error(str(error))
            else:
                st.success(f"已調整信用資金為 {account.capital:,.2f} 元。")


def show_automatic_credit(world, symbols, symbol):
    with st.expander("自動信用交易"):
        if not hasattr(world, "credit_automation"):
            world.credit_automation = AutomatedCredit()
        automation = world.credit_automation
        st.caption(f"每 {INTERVAL} 筆報價重估部位。各角色依訊號與資本決定做多、放空或觀望，並按流動性分批成交。停用後分批平倉。")
        automation.enabled = st.toggle("啟用自動信用買賣", key="afs_credit_auto")
        automation.symbols = st.multiselect(
            "自動監看標的", symbols, default=[symbol], max_selections=3, key="afs_credit_auto_symbols",
            format_func=lambda code: f"{world.markets[code].stock.code or code} · {world.markets[code].stock.name}",
        )
        actor = st.selectbox("查看信用帳戶", ACTORS, key="afs_credit_actor")
        account = automation.accounts[actor]
        show_capital(account, world.timestamp[:10], str(ACTORS.index(actor)))
        _, positions = account.portfolio(world.markets)
        long_shares = sum(row["未平倉股數"] for row in positions if row["方向"] == "融資")
        short_shares = sum(row["未平倉股數"] for row in positions if row["方向"] == "融券")
        st.caption(f"{actor} · 多單 {long_shares:,} 股 · 空單 {short_shares:,} 股 · 可用金額 {account.cash:,.2f} 元")
        if account.settlement:
            st.caption(f"{account.settlement['狀態']} · 缺口 {-account.cash:,.2f} 元")
        if positions:
            st.dataframe(positions, hide_index=True, alt=f"{actor} 的信用部位")
        if account.trades:
            st.dataframe(list(reversed(account.trades[-20:])), hide_index=True, alt=f"{actor} 最近 20 筆信用交易紀錄")
