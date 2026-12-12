"""RoundMind · 战术与选手视角复盘 (离线，64 tick CS2 5v5)

在 roundmind-collector 下安装 requirements-analysis.txt 后运行
    python awareness.py
可选中多份 Demo，也可运行 python awareness.py match.dem -o my-review.html
使用 RoundMind 的回合解析器。该入口不改写桌面版缓存，无需联网或模型密钥。
复盘文件只供本地使用，含选手昵称和不同视角的独立题目，请勿当作反作弊隔离。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from collector.demo import parse_demo
from collector.replay import TICK_RATE as HZ
from demoparser2 import DemoParser


def scored_rounds(match):
    """A server restore can cause two complete copies of one game round."""
    result = []
    for rnd in match["rounds"]:
        if result and rnd["game_round"] == result[-1]["game_round"]:
            result.pop()
        result.append(rnd)
    return result


def checkpoints(match):
    # Filter the global feed down to public notices before generating any prompts.
    feed = defaultdict(list)
    for k in match["kills"]:
        feed[k["round"]].append((k["tick"], "out", k["victim_id"]))
    for event in match.get("c4", ()):
        if event["action"] == "bomb_planted":
            feed[event["round"]].append((event["tick"], "plant", None))

    for rnd in scored_rounds(match):
        initial = rnd["players"]
        if Counter(initial.values()) != {"CT": 5, "T": 5}:
            continue
        alive = set(initial)
        history = []
        groups = defaultdict(list)
        for tick, kind, pid in feed[rnd["number"]]:
            groups[tick].append((kind, pid))
        for tick in sorted(groups):
            if tick < rnd["live_tick"]:
                continue
            prev = Counter(initial[p] for p in alive)
            planted = False
            for kind, pid in groups[tick]:
                if kind == "plant":
                    planted = True
                    history.append((tick, "plant", None))
                elif pid in alive:
                    alive.remove(pid)
                    history.append((tick, "out", pid))
                else:
                    # An unidentified player makes the public count unreliable.
                    alive.clear()
                    break
            left = Counter(initial[p] for p in alive)
            if not left["T"] or not left["CT"]:
                break
            for side, other in (("T", "CT"), ("CT", "T")):
                own = sorted(p for p in alive if initial[p] == side)
                if planted:
                    cue = "已下包"
                elif prev[side] == 5 and left[side] < 5:
                    cue = "首位队友阵亡"
                elif prev[side] > 1 and left[side] == 1:
                    cue = "只剩自己"
                else:
                    continue
                yield {
                    "round": rnd["game_round"],
                    "start": rnd["live_tick"],
                    "end": rnd["end_tick"],
                    "tick": tick,
                    "side": side,
                    "own": own,
                    "pop": [left[side], left[other]],
                    "cue": cue,
                    "notices": [
                        (
                            t,
                            "plant" if k == "plant" else "mate" if initial[p] == side else "other",
                            p if k != "plant" and initial[p] == side else None,
                        )
                        for t, k, p in history
                    ],
                }


def sample(path, points):
    wanted = set()
    for pt in points:
        t = pt["tick"]
        wanted.add(max(pt["start"], t - HZ // 2))
        wanted.update(t + HZ * i for i in [-6, -3] if t + HZ * i >= pt["start"])
        wanted.update(range(t, min(t + 6 * HZ, pt["end"]) + 1, HZ // 4))
    if not wanted:
        return {}
    cols = ["team_num", "is_alive", "X", "Y", "health", "last_place_name", "game_time"]
    data = DemoParser(str(path)).parse_ticks(cols, ticks=sorted(wanted))
    rows = defaultdict(dict)
    for tick, pid, team, alive, x, y, hp, loc, clock in data[["tick", "steamid", *cols]].itertuples(
        index=False, name=None
    ):
        if not alive or not hp or not math.isfinite(hp) or hp <= 0 or team not in (2, 3):
            continue
        if not all(isinstance(v, (float, int)) and math.isfinite(v) for v in (x, y, clock)):
            continue
        rows[tick][str(pid)] = (
            "T" if team == 2 else "CT",
            x,
            y,
            int(hp),
            loc if isinstance(loc, str) and loc else "?",
            clock,
        )
    return dict(rows)


AREAS = {
    "?": "区域未知",
    "BombsiteA": "A 点",
    "BombsiteB": "B 点",
    "CTSpawn": "CT 出生区",
    "TSpawn": "T 出生区",
    "Middle": "中路",
    "TopofMid": "中路上段",
    "LowerMid": "中路下段",
    "SecondMid": "侧道",
    "Banana": "香蕉道",
    "Arch": "拱门",
    "Apartments": "公寓",
    "Balcony": "阳台",
    "Pit": "大坑",
    "Ruins": "遗迹",
    "Library": "书房",
    "Underpass": "下水道",
    "BackAlley": "后巷",
    "Jungle": "丛林",
    "SideAlley": "侧巷",
    "Stairs": "楼梯",
    "Truck": "货车",
    "Shop": "超市",
    "SnipersNest": "中窗",
    "Scaffolding": "脚手架",
    "PalaceInterior": "宫殿内",
    "PalaceAlley": "宫殿小巷",
    "Ladder": "梯子间",
    "Connector": "连接",
    "House": "房屋",
    "TRamp": "T 坡",
    "Outside": "外场",
    "Rafters": "横梁",
    "Control": "控制室",
    "Decon": "消毒间",
    "LockerRoom": "更衣室",
    "Vents": "通风管",
    "Crane": "吊车",
    "Heaven": "高台",
    "Tunnels": "通道",
    "Admin": "办公室",
    "Roof": "屋顶",
    "HutRoof": "小屋顶",
    "Hut": "小屋",
    "Garage": "车库",
    "Observation": "观察室",
    "Trophy": "奖杯室",
    "Vending": "售货机",
    "Silo": "筒仓",
    "Lobby": "大厅",
    "Squeaky": "铁门",
    "Ramp": "斜坡",
    "Mini": "正门",
    "Hell": "高台下",
    "Secret": "外场楼梯",
}


def area(loc, map_id):
    if loc == "Catwalk":
        return "B 小道" if map_id == "de_mirage" else "走廊"
    return AREAS.get(loc, loc)


def dist(a, b):
    return math.hypot(b[1] - a[1], b[2] - a[2])


def prompt_card(point, pid, names, rows, map_id):
    """Allowlist for the prompt. Do not read an opponent row, an outcome or a later frame."""
    t, side = point["tick"], point["side"]
    if pid not in point["own"]:
        return None

    def known(at, player):
        if not (point["start"] <= at <= t):
            return None
        s = rows.get(at, {}).get(player)
        return s if s and s[0] == side else None

    me = known(t, pid)
    if me is None:
        return None
    past = []
    for offset in (-6, -3, 0):
        s = known(t + offset * HZ, pid)
        past.append([offset, area(s[4], map_id) if s else "无采样"])
    mates = []
    for ally in point["own"]:
        if ally == pid:
            continue
        s, prev = known(t, ally), known(t - 3 * HZ, ally)
        place = area(s[4], map_id) if s else "无采样"
        if prev and s and prev[4] != s[4]:
            place = area(prev[4], map_id) + " → " + place
        mates.append([names.get(ally, "队友"), place])
    notices = []
    plant = None
    for tick, k, who in point["notices"]:
        if tick > t:
            continue
        if k == "plant":
            msg = "已下包，未标注地点"
            plant = tick
        elif k == "mate":
            msg = names.get(who, "队友") + " 阵亡"
            previous = known(tick - HZ // 2, who) if tick == t else None
            if previous:
                msg += "（半秒前 · " + area(previous[4], map_id) + "）"
        else:
            msg = "对方少一人"
        notices.append([round((tick - t) / HZ, 2), msg])
    feed = notices[-4:]
    if plant is not None and not any("下包" in v for _, v in feed):
        feed.insert(0, [round((plant - t) / HZ, 2), "已下包，未标注地点"])
    a, b = point["pop"]
    if a == 1:
        ask = "现在只剩我了。哪些消息已经过时？我需要什么新信息才会改主意？"
    elif point["cue"] == "已下包":
        ask = "提示刚响。看看我和队友各在哪儿，下一步有必要改变原来的路线吗？"
    elif a > b:
        ask = "人数还占优。要继续原来的动作吗？哪条信息会让我重新判断？"
    elif a == b:
        ask = "人数刚回到均势。我现在离开这里，队友能接上吗？"
    else:
        ask = "少了队友，我手上有多少信息？现在有理由改变原计划吗？"
    prior = known(t - HZ // 2, pid)
    movement = round(dist(prior, me)) if prior else None
    return {
        "move": movement,
        "r": point["round"],
        "tick": t,
        "sec": round((t - point["start"]) / HZ, 2),
        "name": names[pid],
        "side": side,
        "hp": me[3],
        "place": area(me[4], map_id),
        "pop": point["pop"],
        "mates": mates,
        "past": past,
        "events": feed,
        "cue": point["cue"],
        "ask": ask,
    }


def continuation(point, pid, rows, map_id):
    """Only the subject's own motion is compared, never the round result."""
    t = point["tick"]
    start = rows[t][pid]
    last = start
    after = []
    for sec in range(1, 7):
        tick = t + HZ * sec
        if tick > point["end"]:
            break
        s = rows.get(tick, {}).get(pid)
        if not s or s[0] != start[0] or abs(s[5] - start[5] - sec) > 0.05:
            break
        after.append([sec, area(s[4], map_id), round(dist(last, s))])
        last = s
    if not after:
        return [], "没有连续一秒的本人采样，无法据此评价行动。"
    route = [area(start[4], map_id)]
    for _, loc, _ in after:
        if loc != route[-1]:
            route.append(loc)
    signal = " → ".join(route) if len(route) > 1 else f"各整秒都在{route[0]}附近"
    return (
        after,
        f"{len(after)} 秒内，{signal}。首尾水平净位移约 {round(dist(start, last))} 个游戏单位。",
    )


# Source identifiers for the four manually reviewed demos. Only exact files get annotations.
MATCHES = {
    "054d633e5ec0610d08cbbe25c9ecc7737bae3da80bba8711c5b70419b97cf913": (
        "9z × PARIVISION",
        "matches/2395492/9z-vs-parivision-xse-pro-league-guangzhou-2026",
    ),
    "321cfe8bd30501f9040a9ae0cfaca900b6db1cc6cc6ab026f56b86a5b3e20ddc": (
        "B8 × Vitality",
        "matches/2394170/b8-vs-vitality-iem-atlanta-2026",
    ),
    "bd006dbdbc90a077cb5cf059bb39b51b25b8e35751fa14fab468a5619e4dd299": (
        "MOUZ NXT × Ursa",
        "stats/matches/mapstatsid/226753/ursa-vs-mouz-nxt",
    ),
    "99741c692a26e146f5b861205c7a1843a1ae8a1541f172a90fd7fa5210a0b34e": (
        "RED Canids × 9z",
        "stats/matches/mapstatsid/221001/9z-vs-red-canids",
    ),
}

FOCUS = {
    ("9z × PARIVISION", 22922, "Jame"): (
        "HObbit 刚倒下，人数回到 4 对 4。我现在离开 A 点，谁能接上？",
        "我身边还有一名队友，公寓也有人。另一边刚少了 HObbit，xiELO 还在 B 点。可以考虑往回走，但还缺对方人数的消息。注意，Jame 在通知前半秒已经移动了约 65 个单位，不能说是这条通知让他起步的。",
    ),
    ("9z × PARIVISION", 83545, "Jame"): (
        "还是我在 A 点，还是 HObbit 阵亡。队友的位置变了，我要照搬上次的选择吗？",
        "这次 xiELO 还在香蕉道，另两名队友分处大坑和中路上段。我能先等他更新消息吗？六个整秒采样都在 A 点，首尾相差约 119 个单位。留在这个区域也可以一直在调整位置。两局的差异值得追问，不能据此断定原因。",
    ),
    ("MOUZ NXT × Ursa", 106432, "ay0k"): (
        "刚才和我同在公寓的队友倒了。我们还剩四人，我要马上接着走吗？",
        "人数优势是全队的，眼前未必有人跟得上我。逐 tick 核对后，ay0k 前 1.5 秒水平净移约 178 个单位，接下来的 4.5 秒水平位置几乎没变。这可以是等人、听信息，或原计划的一部分。录像没法替他选出原因。",
    ),
    ("B8 × Vitality", 77434, "apEX"): (
        "我刚从 CT 出生区来到丛林。flameZ 在 A 点附近倒下，我要改掉原来的路线吗？",
        "先把时间分开。暂停前 apEX 已在移动。暂停后约 0.47 秒和 0.97 秒，对方又分别少了一人。到第 3 秒他在 A 点。最初的 4 对 5 和一秒后的 4 对 3，值得分开判断，别拿后来的信息替之前的选择找理由。",
    ),
    ("B8 × Vitality", 83623, "apEX"): (
        "又是 4 对 5。两名队友在宫殿，一名在公寓。我现在最想问队友哪一句？",
        "可以先问「下水道刚才确认了几个人？消息有多新？」队友刚才的位置只能说明他在哪里。六次整秒采样里 apEX 一直在 CT 出生区，仍有小范围移动。不能从停留推断他在犹豫。",
    ),
    ("RED Canids × 9z", 31961, "dgtgod"): (
        "我只剩 9 HP，刚从通风管一带走到消毒间。队友在外场附近倒下，我要马上改变路线吗？",
        "我知道自己的血量，也能看到队友分布，但“外场少一人”还不能回答哪里更急。第一秒后他有一段水平移动很小的时间，到第 6 秒出现在 B 点区域。多层地图上，同一个平面距离也未必对应相同的到达时间。",
    ),
    ("9z × PARIVISION", 64052, "Jame"): (
        "提示响了，我在 B 点，只剩 18 HP。两名队友分别在哪儿，我需要先确认什么？",
        "我可以先确认队友还要多久才能靠近。Jame 前一秒移动较多，之后每秒净位移变小。这里没用下包者的坐标，也没有把提示音当成精准报点。也可以换到同一时刻的 zweih，看看他能得到什么信息。",
    ),
    ("9z × PARIVISION", 64052, "zweih"): (
        "换到同一时刻的 zweih。我人在 A 点。现在队友能告诉我、而我自己还没确认的是什么？",
        "同一个提示，两个人手上的信息不同。zweih 从 A 点经书房到了 CT 出生区。看到两人的路线可以讨论配合，但队内究竟怎么沟通、由谁发起，仍需要语音或本人复述。",
    ),
}


MASK = "CCSPlayerPawn.m_bSpottedByMask"


def context_samples(path, match, points):
    times = set()
    for rnd in scored_rounds(match):
        times.update(range(rnd["live_tick"], rnd["end_tick"] + 1, HZ // 4))
    for pt in points:
        t = pt["tick"]
        times.update(range(t, max(pt["start"] - 1, t - 6 * HZ - 1), -8))
        times.update(range(t, min(pt["end"], t + 6 * HZ) + 1, 8))
        times.update(t - s * HZ for s in [12, 18] if t - s * HZ >= pt["start"])
    if not times:
        return {}
    fields = ["team_num", "is_alive", "last_place_name", MASK]
    parser = DemoParser(str(path))
    data = parser.parse_ticks(fields, ticks=sorted(times))
    if MASK not in data.columns:
        data[MASK] = None
    table = defaultdict(dict)
    for t, uid, team, alive, place, seen in data[["tick", "steamid", *fields]].itertuples(
        index=False, name=None
    ):
        if team not in (2, 3) or not alive:
            continue
        who = (
            tuple(str(x) for x in seen)
            if hasattr(seen, "__iter__") and not isinstance(seen, str)
            else None
        )
        table[t][str(uid)] = (
            "T" if team == 2 else "CT",
            place if isinstance(place, str) and place else "?",
            who,
        )
    return dict(table)


def route_signal(table, rnd, names, map_id):
    """Post-round Mirage candidates only. Use T-side paths, never opponent positions."""
    if map_id != "de_mirage":
        return ""
    opened = rnd["live_tick"]
    directions = {
        "BombsiteB": ({"Catwalk"}, {"Apartments", "Truck"}),
        "BombsiteA": ({"Connector", "Stairs", "Jungle"}, {"PalaceInterior", "Scaffolding", "TRamp"}),
    }
    arrivals = defaultdict(list)
    for who, side in rnd["players"].items():
        if side != "T":
            continue
        previous = None
        sites = set()
        for tick in range(opened, rnd["end_tick"] + 1, HZ // 4):
            state = table.get(tick, {}).get(who)
            if not state or state[0] != "T":
                previous = None
                continue
            loc = state[1]
            if loc in directions and loc not in sites:
                sites.add(loc)
                for branch in directions[loc]:
                    if previous in branch:
                        arrivals[loc].append((tick, who, previous))
            previous = loc
    out = []
    for site, entries in arrivals.items():
        a, b = directions[site]
        pairs = [
            (abs(t - u), t, u, k, z, x, y)
            for t, k, x in entries
            for u, z, y in entries
            if x in a and y in b and k != z
        ]
        if pairs:
            gap, t, u, k, z, x, y = min(pairs)
            if gap <= 4 * HZ:
                data = sorted([(t, k, x), (u, z, y)])
                note = "、".join(
                    f"{names[pid]} 从{area(place, map_id)}在 {(event - opened) / HZ:g} 秒"
                    for event, pid, place in data
                )
                out.append(f"疑似夹 {site[-1]}。{note}进入同一区域。")
        elif (
            site == "BombsiteB"
            and len(entries) >= 3
            and all(item[2] in b for item in entries)
            and max(e[0] for e in entries) - opened <= 35 * HZ
        ):
            out.append(
                f"单路快 B 候选。解冻后 35 秒内，有 {len(entries)} 名队员从公寓或货车一侧进入 B。"
            )
    return " ".join(out)


# These functions produce the debrief only. The prompt never reads team routes,
# smoke intervals, field-level observer lists or the later part of a round.
def smoke_window(events, r, side, t, names):
    opened = {}
    missing = 0
    for e in sorted(events, key=lambda x: x["tick"]):
        if e["round"] != r or e["side"] != side or e["type"] != "smokegrenade" or e["tick"] > t:
            continue
        key = (e.get("actor_id"), e.get("entity_id"))
        if None in key:
            if e["action"] == "start":
                missing += 1
        elif e["action"] == "start":
            opened[key] = e["tick"]
        elif e["action"] == "end":
            opened.pop(key, None)
    result = []
    for (pid, _), start in sorted(opened.items(), key=lambda x: -x[1]):
        result.append([names.get(pid, "队员"), round((t - start) / HZ, 2), start])
    return result, missing


def team_markers(table, side, subject, t, first, last, names):
    """Anonymize in memory. A shared game marker is not proof of sight or attention."""
    overlap = defaultdict(list)
    has_data = False
    for at in range(t - ((t - first) // 8) * 8, last + 1, 8):
        states = table.get(at, {})
        team = {k for k, row in states.items() if row[0] == side}
        if subject not in team:
            continue
        sample = set()
        for opponent in states.values():
            if opponent[0] == side or opponent[2] is None:
                continue
            has_data = True
            peers = team.intersection(opponent[2])
            if subject in peers:
                sample.update(peers - {subject})
        for peer in sorted(sample):
            overlap[peer].append(at)
    if not has_data:
        return None
    out = []
    for k, hits in overlap.items():
        for is_past in (True, False):
            group = [at for at in hits if (at <= t) == is_past]
            if group:
                out.append(
                    [
                        names.get(k, "队友"),
                        round((group[0] - t) / HZ, 2),
                        round((group[-1] - t) / HZ, 2),
                        len(group),
                    ]
                )
    return out


def shape_description(history, side):
    # Use only recorded labels. Distinct regions can be adjacent or on different floors.
    if not history:
        return "缺少区域采样", "现有记录无法辨认当时的团队分布。"
    _sec, counts = history[-1]
    total = sum(counts.values())
    top = max(counts, key=counts.get)
    num = counts[top]
    if total == 1:
        return "单人阶段", "最后一人只能沿用先前的信息。要先分清哪些消息仍有队友可以更新。"
    if total >= 3 and num >= 3 and num * 4 >= total * 3:
        return (
            "多人集中" if side == "T" else "多人集中防守"
        ), f"暂停时，{total} 人中有 {num} 人在{top}。队伍有明显重心，其他区域的消息更新可能更慢。"
    if counts.get("A 点", 0) and counts.get("B 点", 0):
        return (
            "两区同时有人",
            "A、B 两区都还有队友。看两边由谁继续提供消息，不能把区域人数直接当成能同时配合的人数。",
        )
    if num == 1:
        return (
            "队员分处不同区域",
            f"{total} 名队员分布在 {total} 个不同的区域标签里。信息来源分散，各自的到达时间可能不一致。",
        )
    return (
        "局部结伴，其余分散",
        f"至少 {num} 人在{top}。相同的地名可能包含不同高度和遮挡，仍要核对两人的动作有没有重合。",
    )


def debrief(pt, pid, names, map_id, table, match, rnd):
    t, side = pt["tick"], pt["side"]
    start, end = pt["start"], pt["end"]

    def own(at):
        return {
            k: area(state[1], map_id)
            for k, state in table.get(at, {}).items()
            if state[0] == side and state[1] != "?"
        }

    def picture(at):
        return dict(Counter(own(at).values()).most_common())

    # A record every two seconds is used for the opening and mid-round.
    early = [start + s * HZ for s in (8, 20, 40, 60, 80, 100) if start + s * HZ < t - 6 * HZ]
    times = early + [at for at in (t - 6 * HZ, t) if at >= start]
    hist = [[round((at - start) / HZ, 2), picture(at)] for at in times if picture(at)]
    if not hist or hist[-1][0] != round((t - start) / HZ, 2):
        hist = []
    title, read = shape_description(hist, side)
    route = []
    now = own(t)
    for k in [pid] + [q for q in pt["own"] if q != pid]:
        before = own(t - 3 * HZ).get(k) if t - 3 * HZ >= start else None
        route.append(
            [
                names.get(k, "队友"),
                before,
                now.get(k),
                *[own(t + s * HZ).get(k) if t + s * HZ <= end else None for s in (3, 6)],
            ]
        )
    # Only the team as a whole is summarized in the optional end-of-round view.
    # No opponent routes, identities, scores or outcomes are sent to the page.
    later = []
    for sec in range(8, 1 + (end - start) // HZ, 8):
        at = start + sec * HZ
        if at > t + HZ * 6:
            later.append([sec, picture(at)])
    if later:
        later = [later[i] for i in sorted({0, len(later) // 2, len(later) - 1})]
    after = [[round((t - start) / HZ + s, 2), picture(t + s * HZ)] for s in (3, 6) if t + s * HZ <= end]
    smoke, unpaired = smoke_window(match.get("utility", []), rnd["number"], side, t, names)
    marks = team_markers(table, side, pid, t, max(start, t - HZ * 6), min(end, t + HZ * 6), names)
    at_home = [names.get(k, "队友") for k in now if k != pid and now[k] == now.get(pid)]
    if at_home:
        relation = (
            "、".join(at_home)
            + " 和你在同一区域。你们的信息可能重复，也可能各自都只能看到一部分。先核对时间，再判断是否真的能相互照应。"
        )
    elif len(pt["own"]) == 1:
        relation = "你已没有在场队友。最后一条队友消息距今多久？情况还有没有可能已经变了？"
    elif len(now) != len(pt["own"]):
        relation = "当前缺少部分队友的区域采样，无法判断谁能及时接上。"
    else:
        relation = "没有在场队友和你标在同一区域。不同区域也可能相邻，先问清谁已经到、谁还在路上。"
    return {
        "label": title,
        "interpret": read,
        "history": hist,
        "tail": after + later,
        "team": route,
        "relation": relation,
        "marks": marks,
        "smoke": smoke,
        "unpaired": unpaired,
    }


# Human review notes are selected by exact file digest via MATCHES and by player and tick.
# Each includes an alternative explanation or a way to challenge the initial interpretation.
LESSONS = {
    ("9z × PARIVISION", 22922, "Jame"): (
        "分区防守，随后多人换位",
        "我在 A，slaxejezzz 也在，zweih 还在公寓。刚参与交锋的 xiELO 仍在 B。我要想的第一件事，是我一走，A 这边有没有人接得上。",
        "zweih 在 +2.80 秒进入 A，Jame 在 +3.55 秒到 CT 出生区，slaxejezzz 在 +4.19 秒到书房。三个人的动作接在了一起。Jame 提前就在移动，也可能是原计划恰好在此时展开。",
        "如果另一边的观察被烟打断，xiELO 之前的信息就需要更新。烟刚生效，也不代表 Jame 已知道它挡了哪一侧。",
    ),
    ("9z × PARIVISION", 83545, "Jame"): (
        "一侧回收，其他区域保持",
        "我刚从公寓回来，zweih 转去大坑，另一个队友在中路上段。刚参与交锋的是 HObbit，他已经退场了。现在能更新那边情况的是谁？",
        "xiELO 在 +3.13 秒回到 B。另三人接下来 6 秒都没换区域。与第 3 局相比，A 的人员分布和先前参与交锋的人都不同。也可能是 Jame 才刚完成上一轮换位。",
        "这条烟雾记录已有 18.11 秒。录像后来在 +3.95 秒记录其结束，但暂停那一刻不能把这个精确时间当成已知条件。",
    ),
    ("B8 × Vitality", 77434, "apEX"): (
        "一人先动，队友随后换区",
        "我已经走到丛林，ZywOo 在 A。另一侧还有两个人。眼下要判断的是，刚才的消息会不会马上被下一条消息推翻。",
        "ropz 约在 +0.36 秒到了 CT 出生区。此后不到一秒，人数已从 4 对 5 变成 4 对 3。apEX 约在 +2.73 秒到 A。后面的决定可能是在回应新消息，不能拿第 3 秒的形势解释第 0 秒。",
        "即使两个人稍后有共同标记，也不能据此反推暂停时他们视野相通。若其中一人的画面被遮住，原本的同步判断就需要重做。",
    ),
    ("B8 × Vitality", 83623, "apEX"): (
        "多人分布在两侧，中间保留机动",
        "我在 CT 出生区。宫殿里有两名队友，但他俩是一起动，还是一个在走，一个在等？这会影响我对他们还能提供多少信息的判断。",
        "暂停前五个一秒窗口，flameZ 每秒净移约 91 至 111 单位，ropz 只有约 2 至 8。两人同处宫殿，动作节奏却很不同。apEX 可能在等进一步消息，也可能本来就负责留在中间。",
        "假如一人的画面受烟影响，另一人的描述就更重要。即使队友都说“没看到”，也要区分看过和看不到。",
    ),
    ("MOUZ NXT × Ursa", 106432, "ay0k"): (
        "人数占优，局部节奏放慢",
        "我方还有四人，但刚和我同处公寓的人已离场。其他三名队友分处不同区域。此刻我更想知道的是谁能及时给我新的消息。",
        "ay0k 移动约 1.5 秒后，水平位置在随后 4.5 秒几乎没变。xelex 在第 5 秒采样时到了 B。等待配合是一种解释，重新听取信息也是一种解释。",
        "如果公寓一带的观察中断，几秒前的消息就有可能过时。同一条消息从两个人口中重复一次，也不等于获得了两次独立确认。",
    ),
    ("RED Canids × 9z", 31961, "dgtgod"): (
        "分层站位，队员不同步",
        "我只剩 9 HP，刚从通风管来到消毒间。队友的区域标记看起来不远，但他们跟我在同一层吗？",
        "这段的第 1 秒到第 4 秒水平位置变化很小，第 6 秒出现在 B 点区域。可能在等同步，也可能在确认路径。Nuke 存在上下层，地名不能换算成准确的到达时间。",
        "两条己方烟雾的时间不同。若一层画面受遮挡，不能直接推断另一层也看不见。",
    ),
    ("9z × PARIVISION", 64052, "Jame"): (
        "队伍分散，等待重新汇合",
        "我在 B，只有 18 HP。一个队友在 A，另一个刚到 CT 出生区。他们现在能确认我这边的情况吗？",
        "两名队友随后经过 CT 出生区，Jame 仍在 B 区域。可以讨论他是否在等队友，也要保留血量和当前信息限制了选择的可能。",
        "假如隔着烟，队友已经到了附近也未必能复核我看到的情况。先把“到了”和“看到了”分开。",
    ),
    ("9z × PARIVISION", 64052, "zweih"): (
        "同一回合，远端队员赶来汇合",
        "我在 A，另两人分处 B 和 CT 出生区。队友知道的情况我不一定知道。我需要问清什么是刚确认的，什么只是几秒前的信息。",
        "第 1 秒在书房，第 3 秒在 CT 出生区。Jame 在同一时间仍在 B。两人的不同选择与所在区域相符，也可能来自事前约定。",
        "假如有人说“没看见”，需要先问他是否真的有观察条件。这场景不额外假定哪儿有烟。",
    ),
    ("9z × PARIVISION", 30634, "dgt"): (
        "先分散，再集中到 B 区",
        "开局我和大部队不在一起。后来五个人都到过香蕉道，现在四个队友都在 B，只有我还留在香蕉道。我跟过去之后，谁还知道这边的变化？",
        "第 8 秒 dgt 在侧道，第 20 秒在下水道，第 30 秒五人都在香蕉道。下包时四人在 B。仅凭早期分开，不能断言这是刻意假打。也可能只是到达时间不同。",
        "本方有多条烟雾记录。如果队友之间的画面被分隔，“大家都在附近”就不足以证明彼此能看到相同的情况。",
    ),
    ("B8 × Vitality", 112772, "apEX"): (
        "开局集中，随后分批进入 B 区",
        "我们四个人都在公寓。刚才几个人可能在关注同一件事。现在谁还有更新的信息？我会先弄清是不是所有人都只在重复同一条消息。",
        "第 8 秒五人都在房屋，暂停前 12 秒都在后巷，暂停时四人在公寓。3 秒后有三人在 B，mezii 还在公寓。队伍走同一路，时间上仍有先后。",
        "这个片段既有烟雾记录，也有多人共同标记。两者可以同时存在，不足以说明所有人都有同一片无遮挡的视野。",
    ),
}

MIR = "B8 × Vitality"
INF = "9z × PARIVISION"
NEW = {
    (MIR, 50735, "npl"): (
        "我还在公寓，队友已经到了 B。此刻哪些人在等我，哪些人还在路上？",
        "分批夹 B · 两条路线在后半段汇合",
        "我要把第一批人的时间和自己的时间分开。已经有人到了 B，s1zzi 还在下水道。我和他在不同区域，谁能先确认自己到哪了？",
        "解冻后 62.14 秒有四人在 B 小道，npl 在公寓。首批三人先到 B。npl 后来经货车在 83.77 秒入 B，s1zzi 从 B 小道在 83.98 秒入 B，两人只差 14 tick。这个时间差只描述第二批，不能说五人同时到。",
        "假设公寓这边被烟隔开，队友先前看到的情况可能已经变化。两路都有人，不代表两路都能及时更新信息。",
    ),
    (MIR, 119722, "ropz"): (
        "我在宫殿，三名队友都在中路上段。现在能不能认定这局一定会打 A？",
        "开局分路，后段形成夹 A",
        "现在只知道我和队友分开了。中路这批人接下来去哪还没确定，单看这一秒，夹 A 只是一个可能。",
        "到解冻后 44.86 秒，mezii 经连接进入 A。ropz 从宫殿经脚手架在 45.03 秒进入 A。两次区域变化仅差 11 tick，后面的轨迹让“夹 A”这个判断更有依据。不能把它提前三十多秒当作已知计划。",
        "如果其中一路的观察中断，两个地名之间的配合只能暂时记作待确认。",
    ),
    (MIR, 139823, "apEX"): (
        "开局大家分在不同区域，随后又回到了同一侧。哪一步才说明队伍真的换了方向？",
        "默认展开后回收，重心转到 A",
        "我早些时候在下水道。后来四个人都回到出生区，ropz 还在宫殿。队友回收的先后，比“有人曾经去过另一边”更能说明重心在变。",
        "第 24 秒两人在下水道。第 56 秒四人在出生区，ropz 仍在宫殿。第 80 秒已有三人在 A。可以确认回收转 A，但不能断言先前故意制造了假象。",
        "即使早些时候另一边有烟雾，也可能只是原来的安排。要认定假打还需要沟通或更多配合证据。",
    ),
    (INF, 212959, "Jame"): (
        "现在我离大部队较远。回想一下，这一局起初单独行动的也是我吗？",
        "四加一，单独行动的人发生了变化",
        "第 20 秒四人在香蕉道，单独在公寓的是 zweih。现在我在公寓，他和其他人一起。我要重新确认的是当前分工，不能只记开局时的角色。",
        "第 42 秒 zweih 已到香蕉道，Jame 在楼上。第 48 秒依然是四人香蕉道、一人公寓，但单人已经变成 Jame。不能把这个阵型直接等同于夹 B。",
        "一端出现烟雾后，单人一侧仍可能提供信息。能否及时传到队里，需要语音或选手说明。",
    ),
    (INF, 30634, "Jame"): (
        "我们现在集中在 A 一带。只凭刚出现的提示，我能断定大家是什么时候决定换区的吗？",
        "重防方向改变，早于下包提示",
        "还没出现提示时，大家就从 B 一侧往回走了。我要先分清，哪些变化我亲眼经历过，哪些原因只是我的猜测。",
        "解冻后第 22 秒，三人在 B、一人在香蕉道。第 32 秒四人回到 CT 出生区，第 42 秒四人在 A。下包提示到第 52.95 秒才出现。一次集体移动可能来自原计划，也可能来自其他信息。",
        "当时未见己方未结束的烟雾记录，仍然无法推出每个人的画面都清晰。",
    ),
}
for _key, _lesson in NEW.items():
    FOCUS[_key] = (_lesson[0], _lesson[3])
    LESSONS[_key] = _lesson[1:]

# Cases point to independently verifiable scenes rather than generic examples.
# Tuples: family, label, English shortcut, read, boundary, scene, team-only timeline.
BOOK = [
    (
        "进攻",
        "夹 B",
        "B split",
        "从两个不同方向接近 B，时间上有一段能相互配合。Mirage 常见的两路是 B 小道和公寓。",
        "同到 B 不一定是夹 B。先看路线是否不同，再看哪两个人真的在同一段时间到场。",
        (MIR, 50735, "npl"),
        [
            ("62.14 秒", "四人在 B 小道，npl 在公寓"),
            ("68.56–71.02 秒", "小道方向的三名队员先后进入 B"),
            ("83.77 秒", "npl 从公寓经货车进入 B"),
            ("83.98 秒", "s1zzi 从小道进入 B，第二批两人仅差 0.22 秒"),
        ],
    ),
    (
        "进攻",
        "单路快 B",
        "Fast B",
        "开局不久，大部队沿同一方向集中到 B。这里的“快”描述节奏，“单路”描述路线。",
        "如果五人进的是同一个入口，即使时间很接近，也没有第二路夹击的证据。",
        (MIR, 112772, "apEX"),
        [
            ("第 8 秒", "五人在房屋"),
            ("第 10–14 秒", "五人集中在后巷"),
            ("23.38–27.80 秒", "五人先后从公寓进入 B，首尾相差约 4.42 秒"),
        ],
    ),
    (
        "进攻",
        "夹 A",
        "A split",
        "队伍分路接近 A，在后段形成配合。Mirage 可以从中路方向与宫殿方向的进场时间识别。",
        "有人在宫殿、有人在中路，只能说明分路。两侧随后确实向 A 汇合，判断才更有把握。",
        (MIR, 119722, "ropz"),
        [
            ("10.80 秒", "ropz 在宫殿，另三名存活队友在中路上段"),
            ("44.86 秒", "mezii 经连接进入 A"),
            ("45.03 秒", "ropz 经脚手架进入 A，两人只差 0.17 秒"),
        ],
    ),
    (
        "阵型",
        "默认展开",
        "Default",
        "队员在不同区域分工，保留不止一个后续选择。等消息更新后，队伍可能集中，也可能继续分散。",
        "分散的开局可以有严密安排。单看一张截图，很难区分默认展开和预先安排的分路。",
        (MIR, 139823, "apEX"),
        [
            ("第 24 秒", "两人在下水道，其余三人分处侧巷、房屋和宫殿"),
            ("第 56 秒", "四人已回到出生区，只有 ropz 仍在宫殿"),
        ],
    ),
    (
        "阵型",
        "四加一",
        "4 + 1",
        "四个人形成主要群体，一个人单独活动。这个标签只描述人员分配，单独行动的人也可能中途改变。",
        "有一路单人并不自动构成夹击。也不能单凭距离就断定该选手在断后或埋伏。",
        (INF, 212959, "Jame"),
        [
            ("第 20 秒", "四人在香蕉道，zweih 在公寓"),
            ("第 42 秒", "zweih 回到香蕉道，Jame 在楼上"),
            ("第 48 秒", "又是四人在香蕉道，公寓里换成了 Jame"),
        ],
    ),
    (
        "阵型",
        "中路展开",
        "Mid presence",
        "多人先在中路一带活动，后续可从不同方向离开中路。判断重点是这批人最后去了哪里。",
        "到过中路不能证明已经控制了中路。仅看己方录像，尤其要留出这个不确定性。",
        (MIR, 50735, "npl"),
        [
            ("第 20 秒", "三人在中路上段，一人在宫殿，一人在下水道"),
            ("第 64 秒", "四人转到 B 小道，一人在公寓"),
        ],
    ),
    (
        "转变",
        "回收转点",
        "Regroup & rotate",
        "已经散开的队员重新聚拢，团队重心转到另一侧。比较连续几个时点，判断方向什么时候发生改变。",
        "转点说的是发生过的变化。是否从一开始就计划这样打，通常要结合沟通判断。",
        (MIR, 139823, "apEX"),
        [
            ("第 24 秒", "人员仍然分散"),
            ("第 56 秒", "四人回到出生区"),
            ("第 68 秒", "四人在宫殿小巷，一人在宫殿内"),
            ("第 80 秒", "三人已到 A"),
        ],
    ),
    (
        "转变",
        "假打转点",
        "Fake",
        "先有意让另一侧形成错误预期，再把真正的重心放到别处。这里的关键是有意制造误判。",
        "另一边出现过人或烟，只能证明发生过活动。第 17 回合是“能确认转点、无法确认假打”的对照例。",
        (MIR, 139823, "apEX"),
        [
            ("对照例", "第 56 秒回收，第 80 秒重心已到 A"),
            ("仍缺证据", "没有队内沟通，无法把这一局认定为预谋假打"),
        ],
    ),
    (
        "进攻",
        "集中执行",
        "Execute",
        "队伍围绕同一目标，在较短的时间段完成预先分配的多项动作。节奏有快有慢，也可以结合分路。",
        "多人聚集只是线索。投掷记录、进场时间与分工是否配合，决定是否有理由标为协同执行。",
        (INF, 30634, "dgt"),
        [
            ("第 30 秒", "五人在香蕉道"),
            ("第 46.95 秒", "三人到 B，另两人仍在香蕉道"),
            ("第 52.95 秒", "四人在 B，dgt 在香蕉道。此前有多条己方烟雾记录"),
        ],
    ),
    (
        "进攻",
        "慢摸后提速",
        "Contact play",
        "前段移动谨慎，接触发生后，多人节奏明显变化。复盘时要找由慢转快的时点。",
        "只看晚到或静止无法确认慢摸。需要结合移动、可听事件和队内约定。当前样本不强行贴这个标签。",
        None,
        [],
    ),
    (
        "防守",
        "分区防守",
        "Spread defense",
        "队友分处不同区域，分别提供消息。出现人员变化后，再看原来区域的职责有没有人接续。",
        "各区人数看起来相同，提供信息的人、消息新旧和接续时间都可能不同。",
        (INF, 22922, "Jame"),
        [
            ("暂停前 6 秒", "A 和公寓方向三人，B 和遗迹方向两人"),
            ("暂停时", "Jame 在 A，xiELO 在 B"),
            ("约 +2.80 秒", "zweih 进入 A，Jame 已向外移动"),
        ],
    ),
    (
        "防守",
        "重防一侧",
        "Stack",
        "防守人员明显向一侧集中，另一侧的人更少。队伍可能中途改变重心。",
        "录像有时只能证明重防，不能证明为什么重防。仅凭移动结果，不能断言这是赌点。",
        (INF, 30634, "Jame"),
        [
            ("第 22 秒", "三人在 B，一人在香蕉道"),
            ("第 32 秒", "四人在 CT 出生区"),
            ("第 42 秒", "四人在 A，另一个人在公寓"),
            ("第 52.95 秒", "下包提示晚于人员换区"),
        ],
    ),
    (
        "防守",
        "补位与换防",
        "Rotation",
        "一人离开、另一人接续，或多名队员重新分配区域。看变化的先后，判断队友站位带来的影响。",
        "赶到附近和能看见同一片画面是两件事。短暂的区域重叠也不足以确认完整交接。",
        (MIR, 77434, "apEX"),
        [
            ("暂停前 0.13 秒", "apEX 已从 CT 出生区进入丛林"),
            ("约 +0.36 秒", "ropz 进入 CT 出生区"),
            ("约 +2.73 秒", "apEX 到 A"),
            ("约 +3.61 秒", "mezii 从 B 到超市"),
        ],
    ),
    (
        "防守",
        "回防",
        "Retake",
        "目标点已被对方占用后，分散的队员重新汇合，试图夺回目标。复盘关注的是谁先到、谁还没到。",
        "提前补位和下包后回防需要分开记录。仅有下包提示，不能证明所有人都准备回防。",
        (INF, 64052, "zweih"),
        [
            ("提示出现", "Jame 在 B，zweih 在 A，另一人在 CT 出生区"),
            ("约 +3 秒", "两人在 CT 出生区，Jame 仍在 B"),
            ("约 +6 秒", "一人来到遗迹，另一人还在 CT 出生区"),
        ],
    ),
]


def guide(deck):
    result = []
    for family, label, short, meaning, limit, key, trace in BOOK:
        example = None
        if key:
            example = next(
                (
                    i
                    for i, c in enumerate(deck["cards"])
                    if (deck["games"][c["g"]]["title"], c["tick"], c["name"]) == key
                ),
                None,
            )
        result.append(
            [family, label, short, meaning, limit, example, trace if example is not None else []]
        )
    return result


def build_game(idx, match, rows, points, digest, table):
    title, slug = MATCHES.get(digest, (f"本地比赛 {idx + 1}", ""))
    map_id = match.get("map") or "?"
    game = {
        "title": title,
        "map": map_id.removeprefix("de_").capitalize(),
        "rounds": len(scored_rounds(match)),
        "url": "https://www.hltv.org/" + slug if slug else "",
    }
    names = {p["id"]: p["name"] for p in match["players"]}
    cards = []
    rounds = {r["live_tick"]: r for r in scored_rounds(match)}
    candidates = {s: route_signal(table, r, names, map_id) for s, r in rounds.items()}
    for pt in points:
        rnd = rounds[pt["start"]]
        public = defaultdict(list)
        for event in match["kills"]:
            if (
                event["round"] == rnd["number"]
                and event["tick"] <= pt["tick"]
                and event["side"] == pt["side"]
                and event["enemy"]
            ):
                public[round((event["tick"] - pt["tick"]) / HZ, 2)].append(
                    names.get(event["actor_id"], "队友")
                )
        for pid in pt["own"]:
            prompt = prompt_card(pt, pid, names, rows, map_id)
            if not prompt:
                continue
            key = (title, pt["tick"], names[pid])
            prompt["ask"], note = FOCUS.get(key, (prompt["ask"], ""))
            published = {d: list(v) for d, v in public.items()}
            for event in prompt["events"]:
                if event[1] == "对方少一人" and published.get(event[0]):
                    event[1] = published[event[0]].pop(0) + " 参与交锋，对方少一人"
            detail = debrief(pt, pid, names, map_id, table, match, rnd)
            detail["pattern"] = candidates[pt["start"]] if pt["side"] == "T" else ""
            lesson = LESSONS.get(key)
            if lesson:
                detail["label"], detail["thought"], detail["interpret"], detail["ifsmoke"] = lesson
            after, summary = continuation(pt, pid, rows, map_id)
            cards.append(
                dict(
                    g=idx,
                    order=list(FOCUS).index(key) if note else 99,
                    **prompt,
                    note=note,
                    review=detail,
                    after=after,
                    summary=summary,
                )
            )
    return game, cards


def render(deck):
    data = json.dumps(
        {**deck, "guide": guide(deck)}, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )
    return TEMPLATE.replace("__DECK_JSON__", data.replace("<", r"\u003c"))


def main():
    parser = argparse.ArgumentParser(description="RoundMind · 战术与选手视角复盘")
    parser.add_argument("demos", nargs="*", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    use_picker = not args.demos
    if use_picker:
        from tkinter import Tk, filedialog

        root = Tk()
        root.withdraw()
        args.demos = [
            Path(p)
            for p in filedialog.askopenfilenames(
                title="选择 CS2 比赛录像", filetypes=[("CS2 Demo", "*.dem")]
            )
        ]
        if not args.demos:
            return
        if args.output is None:
            filename = filedialog.asksaveasfilename(
                title="保存离线复盘",
                defaultextension=".html",
                filetypes=[("离线复盘", "*.html")],
                initialfile="RoundMind-Team.html",
            )
            if not filename:
                return
            args.output = Path(filename)
        root.destroy()
    dest = args.output or Path("RoundMind-Team.html")
    if dest.suffix.lower() != ".html":
        parser.error("请使用 .html 输出路径")
    deck = {"games": [], "cards": []}
    seen = set()
    for path in args.demos:
        print(f"正在读取 {path.name}", flush=True)
        if path.suffix.lower() != ".dem" or not path.is_file():
            parser.error(f"不是有效的 .dem 路径 {path}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        match = parse_demo(path)
        points = list(checkpoints(match))
        game, cards = build_game(
            len(deck["games"]),
            match,
            sample(path, points),
            points,
            digest,
            context_samples(path, match, points),
        )
        deck["games"].append(game)
        deck["cards"].extend(cards)
        print(f"{game['map']} · {game['rounds']} 回合 · {len(cards)} 个选手视角")
    if not deck["cards"]:
        sys.exit("未取得可用的选手视角，请检查录像是否包含完整的 5v5 回合及玩家采样。")
    if not use_picker and dest.exists():
        parser.error("该文件已存在，请用 -o 指定新的文件名")
    doc = render(deck)
    with dest.open("w" if use_picker else "x", encoding="utf-8") as f:
        f.write(doc)
    print("已保存", dest.resolve())


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RoundMind · CS2 职业战术与决策</title>
<style>
:root{color-scheme:dark;--base:#0b1016;--card:#141c25;--stroke:#2a3743;--text:#edf4f7;--dim:#a2b2c1;--mint:#76efd1;--gold:#ffd082;--ink:#0b3029;--mono:ui-monospace,Consolas,"SFMono-Regular",monospace}
*{box-sizing:border-box}body{margin:0;background:var(--base);color:var(--text);font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
button,select,textarea{color:inherit;font:inherit;border:1px solid var(--stroke);border-radius:8px;background:#101720}
button,select{min-height:39px;cursor:pointer;padding:7px 14px}button{font-weight:550}button:hover:not(:disabled),select:hover{background:#213039;border-color:#50716c}
[hidden]{display:none!important}button:disabled{opacity:.42;cursor:default}:focus-visible{outline:2px solid var(--gold);outline-offset:3px}svg{display:block;flex:none}h1,h2,h3,p{margin:0}
.wrap{width:min(1120px,93%);margin-inline:auto}.row{display:flex;align-items:center;gap:12px}.apart{justify-content:space-between}.flow{flex-wrap:wrap}
header{border-bottom:1px solid var(--stroke);background:#0e151d}.brand{font-size:20px;font-weight:750;letter-spacing:-.8px}.header{min-height:66px}
.desc{font-size:14px;color:var(--dim);padding-left:16px;border-left:1px solid var(--stroke);font-weight:500;letter-spacing:.04em}
.indicator,.muted,footer,small{font-size:13px;color:var(--dim)}.indicator{display:flex;align-items:center;gap:9px}.indicator:before{content:"";width:7px;height:7px;border-radius:50%;background:var(--mint);box-shadow:0 0 0 4px #19322e}
nav{padding-top:22px}.tabs{background:#141e28;border:1px solid var(--stroke);border-radius:10px;padding:3px;gap:3px}.tabs button{background:transparent;color:var(--dim);border:0;min-height:33px;padding:5px 16px}.tabs [aria-pressed=true],.tabs [aria-pressed=true]:hover:not(:disabled){background:#213c39;color:var(--mint)}
#pager{gap:8px}#count{font:14px var(--mono);color:var(--dim);margin-right:6px}#filters{display:grid;grid-template-columns:2fr 1fr 1fr;gap:12px;margin-top:14px}select{width:100%;min-width:0;text-overflow:ellipsis}
.match{padding:26px 0 18px}.title{font-size:clamp(21px,2.3vw,28px);font-weight:680;letter-spacing:-.03em;line-height:1.3}.map{color:var(--mint);background:#16332e;padding:4px 10px;border-radius:5px;font:600 14px var(--mono)}
#clock{font:13px var(--mono);color:var(--dim);text-align:right}.main{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:18px;align-items:start}
.panel{border-radius:16px;background:var(--card);border:1px solid var(--stroke);padding:24px}.kicker{font-size:13px;letter-spacing:.04em;color:var(--mint);font-weight:620}
#name{font-size:30px;font-weight:700;letter-spacing:-.03em;line-height:1.35}#side{font-weight:700;font-family:var(--mono);color:var(--mint)}.who{margin:6px 0;gap:10px}
#score{display:flex;gap:14px;align-items:center;text-align:center;flex:none}#score b{display:block;font:650 32px/1.2 var(--mono)}#score small{font-size:12px}#ours{color:var(--mint)}#theirs{color:var(--gold)}#score em{font:13px var(--mono);color:var(--dim)}
h3{font-weight:600;line-height:1.4;font-size:15px;margin-bottom:13px}.segment{border-top:1px solid var(--stroke);padding-top:20px;margin-top:20px}
#trail{display:flex;gap:1px}.point{flex:1;min-width:0;position:relative}.point:before{display:block;content:"";position:absolute;height:2px;top:6px;background:#344956;left:5px;right:-5px}
.point:after{display:block;content:"";width:8px;height:8px;background:#70899a;border:3px solid var(--card);border-radius:50%;position:absolute;top:0;left:0}
.point:last-child:before{display:none}.point:last-child:after{background:var(--mint);box-shadow:0 0 0 1px #327669}.point:last-child{color:var(--mint)}.point strong{font-size:15px;font-weight:550;padding:21px 6px 1px 0;display:block}
.feed,.mate,.motion{display:flex;gap:12px;align-items:baseline}.feed+.feed,.mate+.mate{margin-top:9px}.time{flex:none;color:var(--dim);font:13px var(--mono);min-width:58px}.feed:last-child .time{color:var(--gold)}
#team{display:grid;grid-template-columns:1fr 1fr;gap:8px}#team .mate{justify-content:space-between;margin:0;gap:8px;padding:6px 10px;background:#101821;border-radius:6px}.mate span:last-child{color:var(--dim);text-align:right}
#question{background:linear-gradient(135deg,#20252b,#151d26 47%);border-color:#37434a}.pause{color:var(--gold);gap:8px}.pause:before{content:"";height:12px;width:3px;background:var(--gold);box-shadow:5px 0 var(--gold);margin-right:6px}
#ask{font-size:clamp(19px,1.7vw,23px);line-height:1.5;font-weight:630;margin:13px 0 20px}.answers{display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-bottom:20px}
.answers button{text-align:left;display:flex;align-items:center;gap:10px;padding:12px;font-size:15px}.answers [aria-pressed=true],.answers [aria-pressed=true]:hover:not(:disabled){border-color:var(--mint);color:var(--mint);background:#193631}
kbd{font:13px var(--mono);border:1px solid #40515c;padding:3px 6px;border-radius:4px;color:var(--dim)}.answers [aria-pressed=true] kbd{color:var(--mint);border-color:#478476}
textarea{display:block;resize:vertical;width:100%;min-height:82px;padding:10px 12px;margin:8px 0 16px}textarea::placeholder{color:#879ba9}
button.primary,button.primary:hover:not(:disabled){background:var(--mint);color:var(--ink);font-weight:700;border:none;font-size:15px;min-height:45px}button.primary:hover:not(:disabled){background:#a9ffe8}
#reveal{width:100%}.fine{font-size:12px;color:var(--dim);margin-top:10px;text-align:center}
#review h2{font-size:21px;margin:6px 0 10px}#decision{color:var(--dim);white-space:pre-wrap;margin:9px 0}#summary{font-size:16px;line-height:1.7;font-weight:550}
#note{background:#152f2d;padding:14px 16px;color:#cff7ed;white-space:pre-wrap;border-radius:8px;line-height:1.8;margin-top:16px}
#future{margin:14px 0 8px}.motion{display:grid;grid-template-columns:37px minmax(72px,1fr) 25% 52px;gap:8px;align-items:center;min-height:30px}.bar{height:5px;border-radius:4px;background:#303f4c}.bar i{display:block;height:100%;border-radius:4px;background:var(--mint)}.dist{font:13px var(--mono);text-align:right}
.footBtns{margin-top:20px}.footBtns button{flex:1}footer{margin:22px auto 30px;border-top:1px solid var(--stroke);padding-top:16px}a{color:var(--mint);text-underline-offset:4px}#source{flex:none}#empty{margin-top:30px}
@media(max-width:880px){.main{grid-template-columns:1fr}.wrap{max-width:680px}.panel{padding:20px}.match{padding:20px 0 14px}#clock{text-align:left}.header{min-height:58px}.desc{font-size:13px}#filters{grid-template-columns:1fr 1fr}#games{grid-column:1/-1}.indicator{display:none}}
@media(max-width:530px){.wrap{width:92%}nav{padding-top:15px;gap:10px!important}.tabs button{padding:5px 10px}.panel{padding:16px;border-radius:12px}#pager{gap:5px}#count{font-size:12px;margin-right:1px}#pager button{padding:6px 9px;font-size:13px;min-height:38px}.header .row{gap:9px}#name{font-size:24px}#score b{font-size:26px}#score{gap:9px}#team .mate{display:block;padding:7px 9px}#team .mate span{display:block;text-align:left}.main{gap:12px}.answers button{padding:11px 9px;font-size:14px;gap:7px}.segment{margin-top:15px;padding-top:15px}.match{gap:8px}.title{font-size:20px}.panel h3{font-size:14px;margin-bottom:10px}#clock{font-size:12px}.point strong{font-size:14px}.feed{gap:7px}.time{min-width:53px;font-size:12px}}
h1,h2{line-height:1.38}h1{font-size:26px}.intro{margin:22px 0 20px}.intro p{margin-top:5px}
#stats{font:13px var(--mono);color:var(--mint)}
.bookgrid{display:grid;grid-template-columns:minmax(275px,1fr) minmax(0,2.15fr);gap:22px;align-items:start}
#cats{gap:6px;margin:0 0 10px}#cats button,#conditions button{font-size:13px;padding:5px 10px;min-height:34px}
#topics{display:grid;gap:5px;max-height:536px;overflow-y:auto;scrollbar-width:thin;scrollbar-color:#334a55 transparent;padding-right:6px}
#topics button{width:100%;display:flex;align-items:center;text-align:left;gap:12px;font-weight:500;min-height:44px}
#topics button small{margin-left:auto;font:12px var(--mono);color:#9aabb9}
#topics b{font:12px var(--mono);opacity:.7}
#book [aria-pressed=true],.switcher [aria-pressed=true]{color:var(--mint);background:#17342f;border-color:#357562}
#topics [aria-pressed=true] small{color:#8edac5}#term{font-size:30px;letter-spacing:-.03em}#english{font:15px var(--mono);color:var(--dim)}
#book article{border-top:2px solid #54c6aa;padding:28px}.casehead{margin:23px 0 13px}#caseMeta{margin:6px 0 0;font-size:18px}#meaning{font-size:17px;margin:15px 0 12px;line-height:1.85}
#limit{border-left:3px solid var(--gold);padding:5px 16px;color:#ecd5ab;background:#242328;line-height:1.85}
#stages{margin:8px 0 18px}.stage{display:grid;grid-template-columns:132px 1fr;gap:10px;padding:11px 0;border-top:1px solid var(--stroke);align-items:baseline}
.stage span:first-child{color:var(--mint);font:13px var(--mono)}#example p,#noCase,.bookfoot{margin-top:18px}#example p{font-size:12px}.bookfoot{margin-bottom:24px}
.switcher{display:flex;flex-wrap:wrap;gap:6px;margin:16px 0 10px}.switcher button{min-height:34px;font-size:13px;padding:6px 10px}
#condition{margin-bottom:14px}#detail{line-height:1.8}#detail h3{font-size:17px;color:var(--mint);margin:12px 0 8px}
#detail p{margin:10px 0}#detail .thought{background:#17312f;padding:12px 15px;border-radius:9px}
#detail summary,#review details>summary{cursor:pointer;color:var(--mint);padding:10px 0;font-size:14px}
#detail details,#movement{margin:12px 0;border-top:1px solid var(--stroke)}
#detail .step{border-bottom:1px solid var(--stroke);padding:8px 0;display:grid;grid-template-columns:72px 1fr;gap:5px}
#detail table{width:100%;font-size:12px;border-collapse:collapse;table-layout:fixed}#detail td,#detail th{border-bottom:1px solid var(--stroke);padding:8px 3px;text-align:left;vertical-align:middle}
#detail th{color:var(--dim);font-weight:500}#detail tr:nth-child(2){color:var(--mint)}
#detail .signal{color:var(--gold)}#review{scroll-margin-top:16px}.pastSide{color:#c2d1d9}
@media(max-width:880px){.bookgrid{grid-template-columns:1fr;gap:14px}#topics{display:flex;gap:7px;overflow-x:auto;padding:0 0 6px}#topics button{flex:none;width:auto;min-height:38px;padding:6px 12px}#topics button small{display:none}#book article{padding:19px}.intro{margin:18px 0 14px}.intro h1{font-size:23px}#term{font-size:24px}#meaning{font-size:15px}#cats{gap:5px}#cats button{padding:5px 9px}.stage{grid-template-columns:1fr;gap:5px}#example p{margin-top:10px}#caseMeta{font-size:16px}#clock{font-size:12px}.main{gap:12px}#book .casehead{margin-top:15px}#detail table{font-size:11px}}
@media(max-width:450px){.main,.bookgrid,.panel,aside{min-width:0}#pager{width:100%;justify-content:flex-end}.tabs{width:100%}.tabs button{flex:1}#num{display:none}#score{gap:5px}.who{gap:6px}#openCase{width:100%}}

</style>
</head>
<body>
<header><div class="wrap row apart header"><div class="row"><svg width="30" height="30" viewBox="0 0 32 32" fill="none" stroke="#76efd1" stroke-width="3.5" aria-hidden="true"><path d="M28.5 12a13 13 0 1 0-3.7 13.45"/><path d="M22.7 14a7 7 0 1 0-2 7.1M16 16h13"/></svg><span class="brand">RoundMind</span><span class="desc">职业战术与决策</span></div><div class="indicator">先判断，再看后续</div></div></header>
<main class="wrap">
<p id="empty" hidden>暂无可用片段，请检查录像采样。</p>
<div id="app" hidden>
<nav class="row flow apart" aria-label="选择复盘片段">
<div class="row tabs"><button id="library">战术库</button><button id="featured">精选</button><button id="all">全部</button></div>
<div class="row" id="pager"><span id="count" aria-live="polite"></span><button id="prev">上一题</button><button id="next">下一题</button></div>
</nav>
<section id="book" hidden>
 <div class="row apart flow intro"><div><h1>职业战术怎么读</h1><p class="muted">先分清人员、路线和时间，再讨论选手的选择。一个回合可以同时符合好几种战术。</p></div><span id="stats"></span></div>
 <div class="bookgrid">
  <aside><div class="row flow" id="cats"></div><div id="topics"></div></aside>
  <article class="panel" aria-live="polite">
   <div class="row apart flow"><div class="row flow"><span class="map" id="group"></span><h2 id="term"></h2><span id="english"></span></div><span class="time" id="num"></span></div>
   <p id="meaning"></p><p id="limit"></p>
   <div id="example">
     <div class="row apart flow casehead"><div><div class="kicker" id="caseTitle"></div><h3 id="caseMeta"></h3></div><a id="sourceMatch" target="_blank" rel="noopener noreferrer">比赛记录 ↗</a></div>
     <div id="stages"></div>
     <div class="row flow"><button id="openCase" class="primary"></button><button id="contrast"></button></div>
     <p class="muted">时间从回合解冻开始计算。这里只给出一方的路线，区域变化不代表选手亲眼所见。</p>
   </div>
   <div id="noCase" class="muted">本组录像未收录可核对的对应案例。可切到其他战术继续对照。</div>
  </article>
 </div>
 <p class="bookfoot muted">按局面识别战术，不为选手虚构指挥语音。进「精选」可以跳过战术说明，先独立判断，再看整局变化。</p>
</section>

<div id="exercise" hidden>
<div id="filters" hidden><select id="games" aria-label="比赛"></select><select id="rounds" aria-label="回合"></select><select id="players" aria-label="选手"></select></div>
<div class="row apart flow match"><div class="row flow"><span class="map" id="map"></span><h1 class="title" id="title"></h1></div><div id="clock"></div></div>
<div class="main">
<section class="panel" aria-label="当时的信息">
<div class="row apart"><div><div class="kicker">你的视角</div><div class="row who flow"><h2 id="name"></h2><span id="side"></span></div><div class="muted" id="state"></div></div>
<div id="score"><div><b id="ours"></b><small>己方存活</small></div><em>vs</em><div><b id="theirs"></b><small>对方存活</small></div></div></div>
<div class="segment"><h3>你刚才所在的区域</h3><div id="trail"></div><p id="moving" class="muted" style="margin-top:10px"></p></div>
<div class="segment"><h3>在场队友 · 箭头表示近 3 秒的区域变化</h3><div id="team"></div></div>
<div class="segment"><h3>最近的公开信息</h3><div id="events"></div></div>
</section>
<section class="panel" id="question">
<div class="row kicker pause" id="cue"></div><h2 id="ask"></h2>
<div class="switcher" id="conditions"><button aria-pressed="true">原情境</button><button aria-pressed="false">假如烟挡住视野</button><button aria-pressed="false">假如队友晚到</button></div>
<p id="condition" class="muted"></p><div class="answers" id="answers" role="group" aria-label="你会怎么做"></div>
<label for="why">我在想什么？还有什么不确定？ <small>选填</small></label>
<textarea id="why" rows="2" maxlength="600" placeholder="我会先……因为……如果……我就改变判断。"></textarea>
<button class="primary" id="reveal" disabled>对照选手接下来的行动</button>
<p class="fine">先选一个行动。可用数字键 1–4 选择，回车查看。</p>
</section>
<section class="panel" id="review" tabindex="-1" hidden>
<div class="kicker">回到录像</div><h2>选手接下来做了什么？</h2><p id="decision"></p>
<div id="detail"></div><details id="movement"><summary>本人后续移动与逐秒数据</summary><p id="summary"></p><div id="future"></div><p class="muted" id="measure">每行显示这一秒的水平净位移（游戏单位），折返可能抵消。</p>
<p id="note"></p></details><p id="reflection" style="margin-top:14px"></p><p class="muted" style="margin-top:12px">行动可以核对，动机仍需本人确认。不同选择不计对错。</p>
<div class="row footBtns"><button id="retry">重新判断</button><button class="primary" id="advance">下一题</button></div>
</section>
</div>
<footer class="row apart flow"><div>作答前只显示本人、己方位置和公开播报。作答后才看队伍走势与录像标记。没有队内语音，无法确认真实意图。<br>区域为录像中的近似地名。笔记仅用于本题，切换或重做时清空。</div><a id="source" hidden rel="noopener noreferrer" target="_blank">比赛来源 ↗</a></footer>
</div>
</div>
</main>
<script type="application/json" id="deck">__DECK_JSON__</script>
<script>
'use strict';
const $=id=>document.getElementById(id);
const {games,cards,guide}=JSON.parse($('deck').textContent);
const choices=['继续走','停一下','改变路线','还需信息'];
const featured=cards.filter(c=>c.note&&c.note.trim()).sort((a,b)=>a.order-b.order);
let mode=featured.length?'featured':'all',list=[],index=0,picked=-1;
function text(id,value){$(id).textContent=value??'—'}
function add(parent,tag,cls,content){
 const el=document.createElement(tag);el.className=cls;
 if(content!=null)el.textContent=String(content);
 parent.append(el);return el;
}
function pressed(el,on){el.setAttribute('aria-pressed',String(on))}
function ago(n){return Number(n)===0?'此刻':Math.abs(Number(n))+' 秒前'}
function choose(i){
 if($('question').hidden)return;
 picked=i;Array.from($('answers').children).forEach((b,k)=>pressed(b,k===i));
 $('reveal').disabled=false;
}
choices.forEach((label,i)=>{
 const btn=add($('answers'),'button','');add(btn,'kbd','',i+1);add(btn,'span','',label);btn.onclick=()=>choose(i);
});
let entry=0,variant=0,category='全部';
const conditionTitles=['原情境','假如烟挡住视野','假如队友晚到'];
function setupBook(){
 $('library').onclick=()=>setMode('book');
 for(const lab of ['全部',...new Set(guide.map(x=>x[0]))]){
   const b=add($('cats'),'button','',lab);
   b.onclick=()=>{category=lab;showEntry(lab==='全部'?0:guide.findIndex(x=>x[0]===lab))};
 }
 Array.from($('conditions').children).forEach((el,i)=>el.onclick=()=>vary(i));
 text('stats',guide.length+' 种战术与阵型 · '+games.reduce((n,g)=>n+g.rounds,0)+' 回合 · '+cards.length+' 个视角');
}
function showEntry(i){
 entry=i;
 const [f,label,en,read,boundary,k,steps]=guide[i];
 if(category!=='全部'&&category!==f)category='全部';
 Array.from($('cats').children).forEach(b=>pressed(b,category===b.textContent));
 $('topics').replaceChildren();
 guide.forEach(([family,term,english],j)=>{
  if(category!=='全部'&&category!==family)return;
  let b=add($('topics'),'button','');add(b,'b','',String(j+1).padStart(2,'0'));add(b,'span','',term);add(b,'small','',english);pressed(b,j===i);
  b.onclick=()=>showEntry(j);
 });
 const active=$('topics').querySelector('[aria-pressed=true]');
 if(active){
  const p=$('topics'),ar=active.getBoundingClientRect(),pr=p.getBoundingClientRect();
  if(ar.right>pr.right||ar.left<pr.left)p.scrollLeft+=ar.left-pr.left;
  if(ar.bottom>pr.bottom||ar.top<pr.top)p.scrollTop+=ar.top-pr.top-pr.height/3;
 }
 text('term',label);text('english',en);text('group',f);text('meaning',read);text('limit',boundary);
 text('num',String(i+1).padStart(2,'0')+' / '+guide.length);
 $('example').hidden=k==null;$('noCase').hidden=k!=null;
 if(k==null)return;
 const c=cards[k],g=games[c.g];
 text('caseTitle',(i===7?'容易误判的例子':'职业回合')+'  ·  '+g.map+'  /  第 '+c.r+' 回合');
 const pro=g.title==='B8 × Vitality'?(c.r<=12?(c.side==='T'?'B8':'Vitality'):(c.side==='T'?'Vitality':'B8')):g.title==='9z × PARIVISION'?(c.r<=12?(c.side==='T'?'9z':'PARIVISION'):(c.side==='T'?'PARIVISION':'9z')):c.name;
 text('caseMeta',g.title+'  ·  '+pro+'（'+c.side+'）');
 $('sourceMatch').hidden=!g.url||!g.url.startsWith('https://');if(!$('sourceMatch').hidden)$('sourceMatch').href=g.url;
 $('stages').replaceChildren();
 for(const [s,t]of steps){const e=add($('stages'),'div','stage');add(e,'span','',s);add(e,'span','',t)}
 text('openCase','换到 '+c.name+' 的视角  →');
 $('openCase').onclick=()=>{
   mode='case';$('book').hidden=true;$('exercise').hidden=false;$('filters').hidden=true;$('pager').hidden=true;
   list=[c];index=0;render();window.scrollTo(0,0);
 };
 const pair=[1,0,0,6,0,2,7,6,1,1,11,10,13,12][i];
 text('contrast','对照看 · '+guide[pair][1]);$('contrast').onclick=()=>showEntry(pair);
}
function vary(i){
 variant=i;picked=-1;$('reveal').disabled=true;
 Array.from($('conditions').children).forEach((b,j)=>pressed(b,i===j));
 for(const b of $('answers').children)pressed(b,false);
 const c=list[index],a=c.mates[0];
 $('conditions').children[2].disabled=!a;
 text('condition',i===0?'只用左侧或上方已经出现的线索作答。':i===1?'假设你原来能看见的区域突然被烟挡住。上一条消息还可靠吗？这是练习条件，未断言录像中发生过。':'假设 '+(a?a[0]:'队友')+' 比原来晚 3 秒到位。你刚才的判断有哪些要改？');
}
function resetExercise(){
 $('detail').replaceChildren();$('movement').open=false;vary(0);
}
function showAnalysis(c){
 const d=c.review,host=$('detail');
 host.replaceChildren();
 const line=(s,k='')=>add(host,'p',k,s),sub=s=>add(host,'h3','',s);
 if(variant)line('你选了“'+conditionTitles[variant]+'”这个假设。下方只展示原录像，不能拿实际结果判断假设下的选择。','signal');
 sub(d.label);
 if(d.thought)line('模拟思路 · '+d.thought,'thought');
 line(d.interpret);
 const ct=add(host,'div','switcher'),box=add(host,'div','');
 const write=(s,k='')=>add(box,'p',k,s);
 const tabs=['回合节奏','队友接应','烟雾影响'];
 function show(k){
   box.replaceChildren();Array.from(ct.children).forEach((b,j)=>pressed(b,k===j));
   if(k===0){
    if(d.pattern&&!d.thought){write('赛后路线推测 · '+d.pattern,'thought');write('每 0.25 秒抽样，双路相隔 4 秒以内标为候选。这是本工具的筛选条件，不能证明原计划。','muted');}
    write('只看己方 · 从解冻开始计时。人数按当时的区域采样汇总。','muted');
    for(const [sec,places] of [...d.history,...d.tail]){
     let e=add(box,'div','step');add(e,'span','time',sec+' 秒');add(e,'span',sec===c.sec?'signal':'',Object.entries(places).map(([a,b])=>a+' × '+b).join(' · ')||'无在场采样');
    }
    write('黄色行是暂停点。后续为赛后回看，未用来生成当时的问题。','muted');
   }else if(k===1){
    write(d.relation);
    const ta=add(box,'table','');
    for (const [ix,row] of [['选手','−3 秒','此刻','+3 秒','+6 秒'],...d.team].entries()){
     let tr=add(ta,'tr','');for(const value of row)add(tr,ix===0?'th':'td','',value??'—');
    }
    write('横线表示没有在场区域样本。','muted');
    write('交叉观察能否成立？','signal');
    if(!d.marks) write('这段缺少可核对的观察标记。');
    else if(!d.marks.length)write('在暂停点前后各最多 6 秒内，未采到你与队友共同标记同一对手的记录。漏采和错时都有可能。');
    else for (const [who,b,e,count] of d.marks){
      const at=x=>x===0?'暂停时':(x<0?'暂停前 ':'暂停后 ')+Math.abs(x)+' 秒';
      write(who+' 与你在'+at(b)+(b===e?'':'至'+at(e))+'之间有 '+count+' 个共同标记采样。');
    }
    write('每 0.125 秒抽样。共同标记只是一条复核线索，无法证明双方画面都清晰、注意到同一目标或形成有效交叉。','muted');
   }else{
    write('回看己方烟雾记录 · 不假设玩家知道全部事件。','signal');
    if(!d.smoke.length)write('暂停时没有可配对的己方未结束记录。不能由此推断画面清晰。');
    for(const [n,age,t]of d.smoke)write(n+' · '+age+' 秒前开始（tick '+t+'）。截至暂停点，尚未记录结束。');
    if(d.unpaired)write('另有 '+d.unpaired+' 条记录缺少关联编号，未判定状态。');
    write(d.ifsmoke||'假如你和队友的观察被烟隔断，“我没看到”就不能说明那里没有变化。上一条消息多久前得到？还有谁能独立确认？','thought');
    write('只按暂停前的开始与结束事件核对。未还原烟雾体积和第一人称画面。','muted');
   }
 }
 tabs.forEach((s,i)=>{const b=add(ct,'button','',s);b.onclick=()=>show(i)});
 show(variant===1?2:variant===2?1:0);
}

function render(){
 resetExercise();
 const c=list[index],g=games[c.g];
 text('count',(index+1)+' / '+list.length);$('prev').disabled=index===0;$('next').disabled=index===list.length-1;
 text('map',g.map);text('title',g.title);
 text('clock','第 '+c.r+' 回合 · 解冻后 '+Number(c.sec).toFixed(2)+' 秒 · tick '+c.tick);
 text('name',c.name);text('side',c.side);text('state',c.place+'  ·  '+(c.hp??'—')+' HP');
 text('moving',c.move==null?'':'刚才半秒内，你的水平净位移约为 '+c.move+' 个游戏单位。');
 text('ours',c.pop[0]);text('theirs',c.pop[1]);
 for(const id of ['trail','events','team','future','decision','note','summary','reflection'])$(id).replaceChildren();
 for(const [t,p] of c.past){let e=add($('trail'),'div','point');add(e,'strong','',p);add(e,'small','',ago(t))}
 for(const [n,p] of c.mates){let e=add($('team'),'div','mate');add(e,'span','',n);add(e,'span','',p)}
 if(!c.mates.length)text('team',c.pop[0]===1?'只剩你一人':'暂无队友位置');
 for(const [t,v] of c.events){let e=add($('events'),'div','feed');add(e,'span','time',ago(t));add(e,'span','',v)}
 if(!c.events.length)text('events','暂无公开事件');
 text('cue','暂停判断 · '+c.cue);text('ask',c.ask);
 picked=-1;$('why').value='';$('reveal').disabled=true;
 for(const b of $('answers').children)pressed(b,false);
 $('review').hidden=true;$('question').hidden=false;$('source').hidden=true;$('source').removeAttribute('href');
}
function options(id,label,items){
 const s=$(id),current=s.value;s.replaceChildren(new Option(label,''));
 for(const [value,name] of items)s.add(new Option(name,String(value)));
 if(items.some(v=>String(v[0])===current))s.value=current;
}
function filter(){
 const g=$('games').value;
 let pool=cards.filter(c=>!g||String(c.g)===g);
 options('rounds','全部回合',[...new Set(pool.map(c=>c.r))].sort((a,b)=>a-b).map(r=>[r,'第 '+r+' 回合']));
 const r=$('rounds').value;pool=pool.filter(c=>!r||String(c.r)===r);
 options('players','全部选手',[...new Set(pool.map(c=>c.name))].sort().map(n=>[n,n]));
 const p=$('players').value;list=pool.filter(c=>!p||p===c.name);
 index=0;render();
}
function setMode(v){
 $('book').hidden=v!=='book';$('exercise').hidden=v==='book';$('pager').hidden=v==='book';
 pressed($('library'),v==='book');

 mode=v;pressed($('all'),v==='all');pressed($('featured'),v==='featured');$('filters').hidden=v!=='all';
 if(mode==='book'){showEntry(entry);return}
 if(mode==='featured'){list=featured;index=0;render()}else filter();
}
function move(i){
 if(i<0||i>=list.length)return;
 index=i;render();window.scrollTo(0,0);
}
function reveal(){
 if(picked<0||$('question').hidden)return;
 const c=list[index];text('decision','你的选择 · '+choices[picked]+($('why').value.trim()?'\n'+$('why').value.trim():''));
 const prompts=['如果你准备继续走，刚才哪条消息支持这个选择？出现什么变化会让你停下？','你想等的具体消息是什么？如果迟迟没等到，多久后会重新判断？','你打算离开现在的位置，原来的队友分工会怎么变？','把你最需要的信息说成一句能直接问队友的话。'];
 text('reflection',prompts[picked]);
 showAnalysis(c);
 text('summary',c.summary||(c.after.length?'':'没有后续有效采样。'));
 const scale=Math.max(1,...c.after.map(a=>Number(a[2])||0));
 for(const [sec,loc,d] of c.after){
  const e=add($('future'),'div','motion');
  add(e,'span','time','+'+sec+'s');add(e,'span','',loc);
  const bar=add(e,'span','bar');add(bar,'i','').style.width=(100*d/scale)+'%';
  add(e,'span','dist',d==null?'—':Math.round(d));
 }
 $('measure').hidden=!c.after.length;$('note').hidden=!c.note;text('note',c.note);
 $('question').hidden=true;$('review').hidden=false;
 text('advance',mode==='case'?'返回战术库':index===list.length-1?(list.length===1?'返回本题':'回到第一题'):'下一题');
 try{let u=new URL(games[c.g].url);if(u.protocol==='https:'){$('source').href=u.href;$('source').hidden=false}}catch{}
 $('review').focus({preventScroll:true});$('review').scrollIntoView({block:'start'});
}
$('featured').disabled=!featured.length;$('featured').onclick=()=>setMode('featured');$('all').onclick=()=>setMode('all');
$('games').onchange=()=>{$('rounds').value='';$('players').value='';filter()};
$('rounds').onchange=()=>{$('players').value='';filter()};$('players').onchange=filter;
$('prev').onclick=()=>move(index-1);$('next').onclick=()=>move(index+1);$('advance').onclick=()=>{if(mode==='case'){setMode('book');window.scrollTo(0,0)}else move((index+1)%list.length)};
$('reveal').onclick=reveal;$('retry').onclick=()=>{render();$('answers').firstElementChild.focus()};
document.addEventListener('keydown',e=>{
 if(mode==='book'||!list.length||e.metaKey||e.ctrlKey||e.altKey||e.target.matches('input,textarea,select'))return;
 if(/^[1-4]$/.test(e.key)){choose(Number(e.key)-1);if(!$('question').hidden)$('reveal').focus()}
 else if(e.key==='Enter'&&!e.target.closest('button,a'))reveal();
 else if(e.key==='ArrowLeft')move(index-1);else if(e.key==='ArrowRight')move(index+1);
});
setupBook();
if(cards.length){
 $('app').hidden=false;
 options('games','全部比赛',games.map((g,i)=>[i,g.title+' · '+g.map]).filter(([i])=>cards.some(c=>c.g===i)));
 setMode('book');
}else $('empty').hidden=false;
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
