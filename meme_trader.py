import json
from typing import Any, Dict, List, Tuple

from datamodel import (
    Listing,
    Observation,
    Order,
    OrderDepth,
    ProsperityEncoder,
    Symbol,
    Trade,
    TradingState,
)


class Logger:
    def __init__(self) -> None:
        self.logs = ""
        self.max_log_length = 3750

    def print(self, *objects: Any, sep: str = " ", end: str = "\n") -> None:
        self.logs += sep.join(map(str, objects)) + end

    def flush(
        self,
        state: TradingState,
        orders: dict[Symbol, list[Order]],
        conversions: int,
        trader_data: str,
    ) -> None:
        base_length = len(
            self.to_json(
                [
                    self.compress_state(state, ""),
                    self.compress_orders(orders),
                    conversions,
                    "",
                    "",
                ]
            )
        )
        max_item_length = (self.max_log_length - base_length) // 3
        print(
            self.to_json(
                [
                    self.compress_state(
                        state,
                        self.truncate(
                            state.traderData if state.traderData else "",
                            max_item_length,
                        ),
                    ),
                    self.compress_orders(orders),
                    conversions,
                    self.truncate(trader_data, max_item_length),
                    self.truncate(self.logs, max_item_length),
                ]
            )
        )
        self.logs = ""

    def compress_state(
        self, state: TradingState, trader_data: str
    ) -> list[Any]:
        return [
            state.timestamp,
            trader_data,
            self.compress_listings(state.listings),
            self.compress_order_depths(state.order_depths),
            self.compress_trades(state.own_trades),
            self.compress_trades(state.market_trades),
            state.position,
            self.compress_observations(state.observations),
        ]

    def compress_listings(
        self, listings: dict[Symbol, Listing]
    ) -> list[list[Any]]:
        compressed = []
        for listing in listings.values():
            compressed.append(
                [listing.symbol, listing.product, listing.denomination]
            )
        return compressed

    def compress_order_depths(
        self, order_depths: dict[Symbol, OrderDepth]
    ) -> dict[Symbol, list[Any]]:
        compressed = {}
        for symbol, order_depth in order_depths.items():
            compressed[symbol] = [
                order_depth.buy_orders,
                order_depth.sell_orders,
            ]
        return compressed

    def compress_trades(
        self, trades: dict[Symbol, list[Trade]]
    ) -> list[list[Any]]:
        compressed = []
        for arr in trades.values():
            for trade in arr:
                compressed.append(
                    [
                        trade.symbol,
                        trade.price,
                        trade.quantity,
                        trade.buyer,
                        trade.seller,
                        trade.timestamp,
                    ]
                )
        return compressed

    def compress_observations(self, observations: Observation) -> list[Any]:
        conversion_observations = {}
        for product, observation in observations.conversionObservations.items():
            conversion_observations[product] = [
                observation.bidPrice,
                observation.askPrice,
                observation.transportFees,
                observation.exportTariff,
                observation.importTariff,
                observation.sugarPrice,
                observation.sunlightIndex,
            ]
        return [observations.plainValueObservations, conversion_observations]

    def compress_orders(
        self, orders: dict[Symbol, list[Order]]
    ) -> list[list[Any]]:
        compressed = []
        for arr in orders.values():
            for order in arr:
                compressed.append([order.symbol, order.price, order.quantity])
        return compressed

    def to_json(self, value: Any) -> str:
        return json.dumps(value, cls=ProsperityEncoder, separators=(",", ":"))

    def truncate(self, value: str, max_length: int) -> str:
        if not value:
            return ""
        if len(value) <= max_length:
            return value
        lo, hi = 0, min(len(value), max_length)
        out = ""
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = value[:mid]
            if len(candidate) < len(value):
                candidate += "..."
            if len(json.dumps(candidate)) <= max_length:
                out = candidate
                lo = mid + 1
            else:
                hi = mid - 1
        return out


logger = Logger()

LIMITS = {"ASH_COATED_OSMIUM": 80, "INTARIAN_PEPPER_ROOT": 80}
ASH_FAIR = 10_000
# ASH taker aggression vs `fair` in `make_orders`: buy if ask < fair - buy_edge,
# sell if bid > fair + sell_edge. Lower edge → more aggressive (more lifts / hits).
# Tuned via ash_edge_sweep.py on edges; ash_meme_grid_sweep.py 4D grid on bt_data
# round 1 (imb 1.5–2.5, inv 3–4, be/se 0.9–1): best total ASH_IMB_MULT=1.5, inv=4,
# edges 1.0/1.0.
ASH_BUY_EDGE = 1.0
ASH_SELL_EDGE = 1.0
ASH_IMB_MULT = 1.5
ASH_INV_STRENGTH = 4.0

# ASH: "classic" = 10k + L1 imbalance + fixed edges (grid-tuned on bt_data; best on val so far).
# "radical" = book-anchored fair + spread edges + asymmetric passives — better on local
# bt_data but worse on official validation; keep off unless re-tuning.
ASH_STRATEGY = "classic"

ASH_RAD_ANCHOR_ON_10K = 0.12
ASH_RAD_MICRO_LEVELS = 4
ASH_RAD_IMB_MULT = 1.0
ASH_RAD_INV_STRENGTH = 5.5
ASH_RAD_EDGE_BASE = 0.72
ASH_RAD_EDGE_SPREAD_COEF = 0.1
ASH_RAD_EDGE_MIN = 0.45
ASH_RAD_EDGE_MAX = 2.8
ASH_RAD_INV_SOFT = 0.26
ASH_RAD_PASSIVE_ADDSIDE = 0.18

PEPPER_SYM = "INTARIAN_PEPPER_ROOT"
# Long-only accumulation: selective lifts + touch bid for remainder; widen cap when
# (a) far from 80 and (b) late session — keeps drift exposure while avoiding deep-stack tax.
PEPPER_LIFT_BASE = 2.0
PEPPER_LIFT_SPREAD_FRAC = 0.35
PEPPER_LIFT_URGENCY = 16.0
PEPPER_EMA_ALPHA = 0.06
PEPPER_DAY_LAST_TS = 1_000_000.0
PEPPER_TIME_URGENCY = 24.0


def best_bid_ask(od: OrderDepth) -> tuple[int | None, int | None]:
    best_bid = max(od.buy_orders) if od.buy_orders else None
    best_ask = min(od.sell_orders) if od.sell_orders else None
    return best_bid, best_ask


def wall_mid(od: OrderDepth) -> float | None:
    bid_wall = min(od.buy_orders) if od.buy_orders else None
    ask_wall = max(od.sell_orders) if od.sell_orders else None
    if bid_wall is not None and ask_wall is not None:
        return (bid_wall + ask_wall) / 2.0
    return None


def l1_imbalance(od: OrderDepth, best_bid: int, best_ask: int) -> float:
    bid_vol = od.buy_orders.get(best_bid, 0)
    ask_vol = abs(od.sell_orders.get(best_ask, 0))
    if bid_vol + ask_vol == 0:
        return 0.0
    return (bid_vol - ask_vol) / (bid_vol + ask_vol)


def microprice_top(
    od: OrderDepth, best_bid: int, best_ask: int, levels: int
) -> float | None:
    bid_ps = sorted(od.buy_orders.keys(), reverse=True)[:levels]
    ask_ps = sorted(od.sell_orders.keys())[:levels]
    num = 0.0
    den = 0.0
    for p in bid_ps:
        v = od.buy_orders[p]
        num += float(p) * float(v)
        den += float(v)
    for p in ask_ps:
        v = abs(od.sell_orders[p])
        num += float(p) * float(v)
        den += float(v)
    if den <= 0:
        return None
    return num / den


def make_orders(
    product: str,
    od: OrderDepth,
    fair: float,
    pos: int,
    limit: int,
    inv_strength: float,
    buy_edge: float = 1.0,
    sell_edge: float = 1.0,
    passive_bid_mult: float = 1.0,
    passive_ask_mult: float = 1.0,
) -> List[Order]:
    orders: List[Order] = []
    best_bid, best_ask = best_bid_ask(od)

    buy_budget = limit - pos
    sell_budget = limit + pos
    buy_used = 0
    sell_used = 0

    for price in sorted(od.sell_orders):
        if buy_used >= buy_budget:
            break
        if price < fair - buy_edge:
            qty = min(abs(od.sell_orders[price]), buy_budget - buy_used)
            if qty > 0:
                orders.append(Order(product, price, qty))
                buy_used += qty
        elif price <= fair and pos < 0:
            qty = min(
                abs(od.sell_orders[price]),
                min(abs(pos), buy_budget - buy_used),
            )
            if qty > 0:
                orders.append(Order(product, price, qty))
                buy_used += qty

    for price in sorted(od.buy_orders, reverse=True):
        if sell_used >= sell_budget:
            break
        if price > fair + sell_edge:
            qty = min(od.buy_orders[price], sell_budget - sell_used)
            if qty > 0:
                orders.append(Order(product, price, -qty))
                sell_used += qty
        elif price >= fair and pos > 0:
            qty = min(
                od.buy_orders[price],
                min(pos, sell_budget - sell_used),
            )
            if qty > 0:
                orders.append(Order(product, price, -qty))
                sell_used += qty

    inv_skew = (pos / limit) * inv_strength
    adj_fair = fair - inv_skew

    bid_wall = min(od.buy_orders) if od.buy_orders else None
    ask_wall = max(od.sell_orders) if od.sell_orders else None

    bid_px = int(bid_wall + 1) if bid_wall is not None else int(adj_fair - 8)
    if best_bid is not None:
        candidate = best_bid + 1
        if candidate < adj_fair:
            bid_px = max(bid_px, candidate)
        elif best_bid < adj_fair:
            bid_px = max(bid_px, best_bid)

    ask_px = int(ask_wall - 1) if ask_wall is not None else int(adj_fair + 8)
    if best_ask is not None:
        candidate = best_ask - 1
        if candidate > adj_fair:
            ask_px = min(ask_px, candidate)
        elif best_ask > adj_fair:
            ask_px = min(ask_px, best_ask)

    buy_room = buy_budget - buy_used
    if buy_room > 0:
        if passive_bid_mult >= 1.0:
            bqty = buy_room
        else:
            bqty = max(0, min(buy_room, int(buy_room * passive_bid_mult)))
        if bqty > 0:
            orders.append(Order(product, bid_px, bqty))

    sell_room = sell_budget - sell_used
    if sell_room > 0:
        if passive_ask_mult >= 1.0:
            sqty = sell_room
        else:
            sqty = max(0, min(sell_room, int(sell_room * passive_ask_mult)))
        if sqty > 0:
            orders.append(Order(product, ask_px, -sqty))

    return orders


class Trader:
    def run(self, state: TradingState):
        result: dict[str, list[Order]] = {}

        trader_state: Dict[str, float] = {}
        if state.traderData:
            try:
                trader_state = json.loads(state.traderData)
            except (json.JSONDecodeError, TypeError):
                trader_state = {}

        for product in state.order_depths:
            od: OrderDepth = state.order_depths[product]
            pos: int = state.position.get(product, 0)
            limit: int = LIMITS.get(product, 50)

            if product == "ASH_COATED_OSMIUM":
                result[product] = self.trade_ash(od, pos, limit)
            elif product == "INTARIAN_PEPPER_ROOT":
                orders, trader_state = self.trade_pepper(
                    od, pos, limit, state.timestamp, trader_state
                )
                result[product] = orders
            else:
                result[product] = []

        trader_data = json.dumps(trader_state, separators=(",", ":"))
        conversions = 0
        logger.flush(state, result, conversions, trader_data)
        return result, conversions, trader_data

    def trade_ash(
        self, od: OrderDepth, pos: int, limit: int
    ) -> List[Order]:
        if ASH_STRATEGY == "radical":
            return self._trade_ash_radical(od, pos, limit)
        fair = float(ASH_FAIR)
        best_bid, best_ask = best_bid_ask(od)
        if best_bid is not None and best_ask is not None:
            fair += l1_imbalance(od, best_bid, best_ask) * ASH_IMB_MULT

        return make_orders(
            "ASH_COATED_OSMIUM",
            od,
            fair,
            pos,
            limit,
            inv_strength=ASH_INV_STRENGTH,
            buy_edge=ASH_BUY_EDGE,
            sell_edge=ASH_SELL_EDGE,
        )

    def _trade_ash_radical(
        self, od: OrderDepth, pos: int, limit: int
    ) -> List[Order]:
        best_bid, best_ask = best_bid_ask(od)
        if best_bid is None or best_ask is None:
            return []

        mid = (float(best_bid) + float(best_ask)) / 2.0
        mp = microprice_top(od, best_bid, best_ask, ASH_RAD_MICRO_LEVELS)
        book = float(mp) if mp is not None else mid
        spread = float(int(best_ask) - int(best_bid))
        imb = l1_imbalance(od, best_bid, best_ask)
        fair = (
            ASH_RAD_ANCHOR_ON_10K * float(ASH_FAIR)
            + (1.0 - ASH_RAD_ANCHOR_ON_10K) * book
            + imb * ASH_RAD_IMB_MULT
        )

        edge = ASH_RAD_EDGE_BASE + ASH_RAD_EDGE_SPREAD_COEF * spread
        edge = max(ASH_RAD_EDGE_MIN, min(ASH_RAD_EDGE_MAX, edge))

        inv_ratio = pos / float(limit)
        pbm, pam = 1.0, 1.0
        if inv_ratio > ASH_RAD_INV_SOFT:
            pbm = ASH_RAD_PASSIVE_ADDSIDE
        elif inv_ratio < -ASH_RAD_INV_SOFT:
            pam = ASH_RAD_PASSIVE_ADDSIDE

        return make_orders(
            "ASH_COATED_OSMIUM",
            od,
            fair,
            pos,
            limit,
            inv_strength=ASH_RAD_INV_STRENGTH,
            buy_edge=edge,
            sell_edge=edge,
            passive_bid_mult=pbm,
            passive_ask_mult=pam,
        )

    def trade_pepper(
        self,
        od: OrderDepth,
        pos: int,
        limit: int,
        timestamp: int,
        trader_state: Dict[str, float],
    ) -> Tuple[List[Order], Dict[str, float]]:
        if not od.sell_orders:
            return [], trader_state

        buy_budget = limit - pos
        if buy_budget <= 0:
            return [], trader_state

        best_bid, best_ask = best_bid_ask(od)
        wm = wall_mid(od)
        if best_bid is None or best_ask is None or wm is None:
            return _pepper_full_sweep(od, buy_budget), trader_state

        mid = (best_bid + best_ask) / 2.0
        ema_key = "pepper_ema_mid"
        if ema_key not in trader_state:
            trader_state[ema_key] = mid
        else:
            a = PEPPER_EMA_ALPHA
            trader_state[ema_key] = (1.0 - a) * float(
                trader_state[ema_key]
            ) + a * mid

        ref = max(float(wm), float(trader_state[ema_key]))
        spread = float(max(0, best_ask - best_bid))
        urgency = (limit - pos) / float(limit)
        t = min(1.0, max(0.0, float(timestamp) / PEPPER_DAY_LAST_TS))
        time_boost = (t * t) * PEPPER_TIME_URGENCY
        lift_cap = (
            ref
            + PEPPER_LIFT_BASE
            + PEPPER_LIFT_SPREAD_FRAC * spread
            + urgency * PEPPER_LIFT_URGENCY
            + time_boost
        )

        orders: List[Order] = []
        for price in sorted(od.sell_orders):
            if buy_budget <= 0:
                break
            if float(price) > lift_cap:
                break
            qty = min(abs(od.sell_orders[price]), buy_budget)
            if qty > 0:
                orders.append(Order(PEPPER_SYM, price, qty))
                buy_budget -= qty

        if buy_budget > 0:
            if float(best_ask) <= lift_cap:
                orders.append(Order(PEPPER_SYM, best_ask, buy_budget))
            else:
                bid_px = best_bid + 1
                if bid_px >= best_ask:
                    bid_px = best_ask
                orders.append(Order(PEPPER_SYM, bid_px, buy_budget))

        return orders, trader_state


def _pepper_full_sweep(od: OrderDepth, buy_budget: int) -> List[Order]:
    """Meme-style sweep when book is too thin for wall_mid / touch."""
    orders: List[Order] = []
    for price in sorted(od.sell_orders):
        if buy_budget <= 0:
            break
        qty = min(abs(od.sell_orders[price]), buy_budget)
        if qty > 0:
            orders.append(Order(PEPPER_SYM, price, qty))
            buy_budget -= qty
    if buy_budget > 0:
        best_ask = min(od.sell_orders)
        orders.append(Order(PEPPER_SYM, best_ask, buy_budget))
    return orders
