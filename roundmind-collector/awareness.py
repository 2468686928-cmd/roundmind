"""RoundMind · 选手视角意识复盘 (离线，64 tick CS2 5v5)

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


def build_game(idx, match, rows, points, digest):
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
    for pt in points:
        for pid in pt["own"]:
            prompt = prompt_card(pt, pid, names, rows, map_id)
            if not prompt:
                continue
            key = (title, pt["tick"], names[pid])
            prompt["ask"], note = FOCUS.get(key, (prompt["ask"], ""))
            after, summary = continuation(pt, pid, rows, map_id)
            cards.append(
                dict(
                    g=idx,
                    order=list(FOCUS).index(key) if note else 99,
                    **prompt,
                    note=note,
                    after=after,
                    summary=summary,
                )
            )
    return game, cards


def render(deck):
    data = json.dumps(deck, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return TEMPLATE.replace("__DECK_JSON__", data.replace("<", r"\u003c"))


def main():
    parser = argparse.ArgumentParser(description="RoundMind · 选手视角意识复盘")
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
                initialfile="RoundMind-awareness.html",
            )
            if not filename:
                return
            args.output = Path(filename)
        root.destroy()
    dest = args.output or Path("RoundMind-awareness.html")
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
        game, cards = build_game(len(deck["games"]), match, sample(path, points), points, digest)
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
<title>RoundMind · 选手视角复盘</title>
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
</style>
</head>
<body>
<header><div class="wrap row apart header"><div class="row"><svg width="30" height="30" viewBox="0 0 32 32" fill="none" stroke="#76efd1" stroke-width="3.5" aria-hidden="true"><path d="M28.5 12a13 13 0 1 0-3.7 13.45"/><path d="M22.7 14a7 7 0 1 0-2 7.1M16 16h13"/></svg><span class="brand">RoundMind</span><span class="desc">CS2 意识复盘</span></div><div class="indicator">先判断，再看后续</div></div></header>
<main class="wrap">
<p id="empty" hidden>暂无可用片段，请检查录像采样。</p>
<div id="app" hidden>
<nav class="row flow apart" aria-label="选择复盘片段">
<div class="row tabs"><button id="featured">精选</button><button id="all">全部</button></div>
<div class="row" id="pager"><span id="count" aria-live="polite"></span><button id="prev">上一题</button><button id="next">下一题</button></div>
</nav>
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
<div class="answers" id="answers" role="group" aria-label="你会怎么做"></div>
<label for="why">我在想什么？还有什么不确定？ <small>选填</small></label>
<textarea id="why" rows="2" maxlength="600" placeholder="我会先……因为……如果……我就改变判断。"></textarea>
<button class="primary" id="reveal" disabled>对照选手接下来的行动</button>
<p class="fine">先选一个行动。可用数字键 1–4 选择，回车查看。</p>
</section>
<section class="panel" id="review" tabindex="-1" hidden>
<div class="kicker">回到录像</div><h2>选手接下来做了什么？</h2><p id="decision"></p>
<p id="summary"></p><div id="future"></div><p class="muted" id="measure">每行显示这一秒的水平净位移（游戏单位），折返可能抵消。</p>
<p id="note"></p><p id="reflection" style="margin-top:14px"></p><p class="muted" style="margin-top:12px">行动可以核对，动机仍需本人确认。不同选择不计对错。</p>
<div class="row footBtns"><button id="retry">重新判断</button><button class="primary" id="advance">下一题</button></div>
</section>
</div>
<footer class="row apart flow"><div>仅使用已发生的公开事件、本人状态和队友信息。无队内语音和敌方坐标，无法确认实际听见或看见了什么。<br>区域为录像中的近似地名。笔记仅用于本题，切换或重做时清空。</div><a id="source" hidden rel="noopener noreferrer" target="_blank">比赛来源 ↗</a></footer>
</div>
</main>
<script type="application/json" id="deck">__DECK_JSON__</script>
<script>
'use strict';
const $=id=>document.getElementById(id);
const {games,cards}=JSON.parse($('deck').textContent);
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
function render(){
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
 mode=v;pressed($('all'),v==='all');pressed($('featured'),v==='featured');$('filters').hidden=v!=='all';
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
 text('advance',index===list.length-1?(list.length===1?'返回本题':'回到第一题'):'下一题');
 try{let u=new URL(games[c.g].url);if(u.protocol==='https:'){$('source').href=u.href;$('source').hidden=false}}catch{}
 $('review').focus({preventScroll:true});$('review').scrollIntoView({block:'nearest'});
}
$('featured').disabled=!featured.length;$('featured').onclick=()=>setMode('featured');$('all').onclick=()=>setMode('all');
$('games').onchange=()=>{$('rounds').value='';$('players').value='';filter()};
$('rounds').onchange=()=>{$('players').value='';filter()};$('players').onchange=filter;
$('prev').onclick=()=>move(index-1);$('next').onclick=()=>move(index+1);$('advance').onclick=()=>move((index+1)%list.length);
$('reveal').onclick=reveal;$('retry').onclick=()=>{render();$('answers').firstElementChild.focus()};
document.addEventListener('keydown',e=>{
 if(!list.length||e.metaKey||e.ctrlKey||e.altKey||e.target.matches('input,textarea,select'))return;
 if(/^[1-4]$/.test(e.key)){choose(Number(e.key)-1);if(!$('question').hidden)$('reveal').focus()}
 else if(e.key==='Enter'&&!e.target.closest('button,a'))reveal();
 else if(e.key==='ArrowLeft')move(index-1);else if(e.key==='ArrowRight')move(index+1);
});
if(cards.length){
 $('app').hidden=false;
 options('games','全部比赛',games.map((g,i)=>[i,g.title+' · '+g.map]).filter(([i])=>cards.some(c=>c.g===i)));
 setMode(mode);
}else $('empty').hidden=false;
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
