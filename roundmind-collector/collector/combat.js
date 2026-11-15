class CombatReport {
  constructor(element, readJSON, replay) {
    this.el = element;
    this.readJSON = readJSON;
    this.replay = replay;
    this.revision = 0;
    this.filters = {team: 'combat-team', player: 'combat-player', side: 'combat-side', round_number: 'combat-round'};
    element('open-combat').onclick = () => this.open();
    for (const id of Object.values(this.filters)) element(id).onchange = () => this.load();
    element('combat-kind').onchange = () => this.renderEvidence();
    element('combat-sort').onchange = () => this.renderEvidence();
  }

  setMatch(result) {
    ++this.revision;
    this.matchId = result.id;
    this.names = new Map(result.players.map(player => [player.id, player.name]));
    this.data = null;
    this.el('combat').hidden = true;
    this.el('combat-report').hidden = true;
    this.el('combat-kind').value = '';
    this.el('combat-sort').value = '';
    this.el('combat-side').value = '';
    this.el('combat-team').replaceChildren(new Option('全部', ''), new Option('队伍 A', 'A'), new Option('队伍 B', 'B'));
    this.el('combat-player').replaceChildren(new Option('全部', ''), ...result.players.map(player =>
      new Option(player.name, player.id)));
    this.el('combat-round').replaceChildren(new Option('全部', ''), ...result.rounds.map(round =>
      new Option(`第 ${round.number} 回合`, round.number)));
  }

  open() {
    const panel = this.el('combat');
    if (panel.hidden) {
      for (const key of ['player', 'side', 'round_number']) this.el(this.filters[key]).value = this.el(key).value;
      panel.hidden = false;
      this.load();
    }
    this.el('combat-title').focus();
  }

  async load() {
    if (!this.matchId) return;
    const revision = ++this.revision;
    const params = new URLSearchParams();
    params.set('context', 'true');
    for (const [key, id] of Object.entries(this.filters)) {
      const value = this.el(id).value;
      if (value) params.set(key, value);
    }
    this.data = null;
    this.el('combat-report').hidden = true;
    this.el('combat-status').textContent = '正在汇总当前筛选的交火…';
    try {
      const data = await this.readJSON(await fetch(`/api/analysis/${this.matchId}/combat?${params}`));
      if (revision !== this.revision) return;
      this.data = data;
      this.render();
    } catch (error) {
      if (revision === this.revision) this.el('combat-status').textContent = error.message;
    }
  }

  name(id) {
    return this.names.get(id) ?? '未知玩家';
  }

  rate(numerator, denominator) {
    return denominator ? `${numerator}/${denominator}（${(100 * numerator / denominator).toFixed(1)}%）` : '—';
  }

  distance(row) {
    return row.nearest_teammate_median == null
      ? '—'
      : `${Math.round(row.nearest_teammate_median)} 单位（${row.position_samples}）`;
  }

  fillRows(id, rows, columns) {
    const table = this.el(id);
    table.replaceChildren();
    for (const row of rows) {
      const tr = table.insertRow();
      for (const value of row) tr.insertCell().textContent = value ?? '—';
    }
    if (!rows.length) {
      const td = table.insertRow().insertCell();
      td.colSpan = columns;
      td.textContent = '当前筛选没有可汇总的记录。';
    }
  }

  render() {
    const data = this.data;
    const context = this.el('combat-context');
    context.replaceChildren();
    const add = (entry, label, summary, player = null) => {
      const row = context.insertRow();
      row.insertCell().textContent = `第 ${entry.round} 回合 · tick ${entry.tick}`;
      row.insertCell().textContent = label;
      row.insertCell().textContent = summary;
      const cell = row.insertCell();
      if (!this.replay?.available(entry.round) || !summary) {
        cell.textContent = '证据缺失';
        return;
      }
      const button = document.createElement('button');
      button.textContent = '定位复盘';
      button.onclick = async () => {
        if (!player) this.el('replay-trails').value = entry.side;
        await this.replay.open(entry.round, {tick: entry.tick, kind: 'context'}, true, null, player);
      };
      cell.append(button);
    };
    for (const shape of data.formations) {
      const count = Object.keys(shape.players).length;
      add(shape, `${shape.side} 方开局`, `坐标 ${count}/${shape.expected} · ` +
        (shape.spread == null ? '五人跨度不可计算' : `五人跨度 ${Math.round(shape.spread)} 单位`));
    }
    for (const episode of data.clutches) {
      add(episode, `${episode.side} 方 1v${episode.opponents.length}`,
        `${this.name(episode.player)} · ${episode.hp ?? '未知'} HP · ${episode.weapon ?? '武器缺失'} · ${episode.won ? '赢下' : '输掉'}该回合`,
        episode.player);
    }
    const economy = this.el('combat-economy');
    economy.replaceChildren();
    if (!data.economy_rounds.some(entry => entry.available)) {
      const cell = economy.insertRow().insertCell();
      cell.colSpan = 3;
      cell.textContent = '当前缓存没有经济与 C4 数据。可重新导入原 Demo。';
    }
    for (const entry of data.economy_rounds.filter(item => item.available)) {
      const row = economy.insertRow();
      row.insertCell().textContent = `第 ${entry.round} 回合 · ${entry.side}`;
      row.insertCell().textContent = `${entry.equipment == null ? '合计不可计算' : '$' + entry.equipment} · ${entry.won ? '胜' : '负'}`;
      const cell = row.insertCell();
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = `成员装备、${entry.purchases.length} 条购买记录、${entry.c4.length} 个 C4 事件`;
      details.append(summary);
      if (entry.plant_tick != null) {
        const phase = document.createElement('p');
        phase.textContent = `以安装 C4 的 tick ${entry.plant_tick} 划分安装前与安装后阶段。`;
        details.append(phase);
      }
      for (const [id, wallet] of Object.entries(entry.players)) {
        const line = document.createElement('p');
        line.textContent = `${this.name(id)} · 装备 ${wallet.equipment ?? '缺失'} · 余额 ${wallet.balance ?? '缺失'}`;
        details.append(line);
      }
      for (const purchase of entry.purchases) {
        const line = document.createElement('div');
        line.textContent = `tick ${purchase.tick} · ${this.name(purchase.actor_id)} · ${purchase.item ?? '物品缺失'} · ${purchase.cost ?? '价格缺失'}${purchase.was_sold ? ' · 退款/出售记录' : ''}`;
        details.append(line);
      }
      for (const event of entry.c4) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = `${c4ActionLabel(event)} · tick ${event.tick}`;
        button.disabled = !this.replay?.available(event.round);
        button.onclick = () => this.replay.open(event.round, event);
        details.append(button, ' ');
      }
      cell.append(details);
    }
    const identity = data.team_identity;
    const coverage = `${data.replay_rounds.length} 个回合有位置复盘。`;
    this.el('combat-status').textContent = data.assists_available
      ? coverage : coverage + ' 助攻字段不可用。旧缓存可重新导入原 Demo。';
    this.el('combat-rosters').textContent = identity.anchor_round
      ? `按第 ${identity.anchor_round} 回合的 5 对 5 阵容识别，${identity.mapped_rounds}/${identity.total_rounds} 回合可归队。 ` +
        Object.entries(identity.lineups).map(([team, players]) => `队伍 ${team} · ${players.map(id => this.name(id)).join('、')}`).join('。 ')
      : '录像没有可作为锚点的完整 5 对 5 阵容。可查看个人数据。';
    this.fillRows('combat-teams', data.teams.map(row => [
      row.name, this.rate(row.wins, row.rounds), this.rate(row.opening_wins, row.opening_kills),
      this.rate(row.avenged_deaths, row.eligible_deaths), row.trade_kills, this.distance(row),
      row.flash_followup_kills, row.flash_assists
    ]), 8);
    const players = [...data.players].sort((a, b) => b.rounds - a.rounds || b.kills - a.kills);
    this.fillRows('combat-players', players.map(row => [
      row.name, row.rounds,
      row.kast_pct == null ? `—（${row.kast_known_rounds}/${row.rounds} 回合已确认）` : `${row.kast_pct.toFixed(1)}%`,
      `${row.opening_kills} / ${row.opening_deaths}`, this.rate(row.avenged_deaths, row.eligible_deaths),
      row.trade_kills, this.distance(row), row.flash_setup_kills, row.flash_followup_kills, row.flash_assists
    ]), 10);
    this.renderEvidence();
    this.el('combat-report').hidden = false;
  }

  renderEvidence() {
    if (!this.data) return;
    const kind = this.el('combat-kind').value;
    const predicates = {
      opening: row => row.opening,
      trade: row => row.trade,
      'no-trade': row => row.kill.actor_id && row.kill.victim_id && !row.trade,
      position: row => row.position.status === 'sampled',
      flash: row => row.flash,
      'flash-assist': row => row.kill.flash_assist && row.kill.assister_id
    };
    const rows = predicates[kind] ? this.data.evidence.filter(predicates[kind]) : [...this.data.evidence];
    if (this.el('combat-sort').value === 'distance') {
      rows.sort((a, b) => (b.position.distance ?? -1) - (a.position.distance ?? -1));
    }
    const table = this.el('combat-evidence');
    table.replaceChildren();
    this.el('combat-evidence-status').textContent = `${rows.length} 条对应的敌方击杀记录。`;
    for (const item of rows) {
      const {kill, trade, flash, position} = item;
      const tr = table.insertRow();
      tr.insertCell().textContent = `第 ${kill.round} 回合 · ${kill.tick}`;
      tr.insertCell().textContent = `${this.name(kill.actor_id)} → ${this.name(kill.victim_id)} · ${kill.weapon}${item.opening ? ' · 首杀' : ''}`;
      const nearby = tr.insertCell();
      if (position.status === 'sampled') {
        nearby.textContent = `${this.name(position.player_id)} · ${Math.round(position.distance)} 单位 · 高差 ${Math.round(position.height)}`;
      } else {
        nearby.textContent = position.status === 'none_alive' ? '已采样队友均阵亡' : '缺少位置采样';
      }
      tr.insertCell().textContent = trade
        ? `${this.name(trade.actor_id)} · +${trade.tick - kill.tick} tick` : '—';
      const flashes = [];
      if (flash) flashes.push(`${this.name(flash.actor_id)} · 窗口重叠`);
      if (kill.flash_assist && kill.assister_id) flashes.push(`${this.name(kill.assister_id)} · 游戏助攻`);
      tr.insertCell().textContent = flashes.join('；') || '—';
      const actions = tr.insertCell();
      const lastShot = item.death_context?.last_shot;
      for (const [event, text, player] of [[kill, '交火'], [trade, '回击'], [flash, '受闪'],
        [lastShot, '阵亡前最后开枪', kill.victim_id]]) {
        if (!event || !this.replay?.available(event.round)) continue;
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = text;
        button.onclick = () => this.replay.open(event.round, event, true, null, player);
        actions.append(button, ' ');
      }
      if (!actions.children.length) actions.textContent = '—';
      const review = document.createElement('details');
      const title = document.createElement('summary');
      title.textContent = '复盘与训练';
      if (item.death_context) {
        const view = document.createElement('p');
        const {yaw, pitch, view_tick: viewTick} = item.death_context;
        view.textContent = `朝向 ${viewTick == null ? '采样缺失' : 'tick ' + viewTick} · yaw ${yaw ?? '缺失'} / pitch ${pitch ?? '缺失'} · ` +
          (lastShot ? `此前三秒内最后开枪 tick ${lastShot.tick}，速度 ${lastShot.speed == null ? '缺失' : Math.round(lastShot.speed) + ' 单位/秒'}`
            : '此前三秒内未记录到该选手开枪');
        review.append(title, view);
      }
      const questions = document.createElement('ul');
      const prompts = [];
      if (item.opening) {
        prompts.push('这是本回合首个敌方击杀。回看接触前五秒，确认双方拿到的信息、道具和撤退路线。');
      }
      if (!trade && position.status === 'sampled') {
        prompts.push('阵亡后五秒内没有记录到队友回击。检查最近队友的视线、持枪和移动路线，再判断是否存在补枪机会。');
        prompts.push('双人训练时复现这次接触位置，练习第一人接触与第二人出枪的时机，记录能否共同看到目标。');
      }
      if (position.status === 'none_alive') {
        prompts.push('采样中其他队友均已阵亡。回看残局人数、剩余时间和目标位置，检查这次接触的必要性。');
      }
      if (flash) {
        prompts.push('这次枪杀与队友造成的受闪时段重叠。对照爆闪、出身位与开枪时刻，复现投掷和跟进配合。');
      }
      if (!prompts.length) {
        prompts.push('回看接触前五秒与交火结束，检查准星预瞄、掩体和转移路线。结合当时信息记录一个可尝试的调整。');
      }
      for (const prompt of prompts) {
        const item = document.createElement('li');
        item.textContent = prompt;
        questions.append(item);
      }
      if (!title.parentNode) review.append(title);
      review.append(questions);
      const storageKey = `roundmind.review.v1.${this.matchId}.${kill.round}.${kill.tick}.${kill.id}`;
      const reviewUrl = `/api/analysis/${this.matchId}/review/${kill.id}`;
      const noteLabel = document.createElement('label');
      noteLabel.textContent = '我的复盘笔记';
      const note = document.createElement('textarea');
      note.maxLength = 2000;
      note.rows = 4;
      note.placeholder = '记录当时的信息、准备尝试的调整，以及训练后的结果。';
      noteLabel.append(note);
      const stageLabel = document.createElement('label');
      stageLabel.textContent = '自记训练状态';
      const stage = document.createElement('select');
      stage.append(new Option('待复盘', 'review'), new Option('准备练习', 'planned'),
        new Option('已练习，待比赛验证', 'practiced'), new Option('已在后续比赛复查', 'checked'));
      stageLabel.append(stage);
      const saved = document.createElement('p');
      saved.setAttribute('role', 'status');
      saved.textContent = '正在读取本机笔记…';
      const restore = record => {
        if (record && typeof record.note === 'string' &&
            ['review', 'planned', 'practiced', 'checked'].includes(record.stage)) {
          note.value = record.note.slice(0, 2000);
          stage.value = record.stage;
        }
      };
      const save = document.createElement('button');
      save.type = 'button';
      save.textContent = '保存笔记和状态';
      note.disabled = stage.disabled = save.disabled = true;
      fetch(reviewUrl).then(this.readJSON).then(record => {
        restore(record || JSON.parse(localStorage.getItem(storageKey) || 'null'));
        saved.textContent = '笔记保存在本机。训练状态由你记录。';
      }).catch(() => {
        saved.textContent = '已有笔记暂时无法读取。';
      }).finally(() => {
        note.disabled = stage.disabled = save.disabled = false;
      });
      save.onclick = async () => {
        note.disabled = stage.disabled = save.disabled = true;
        try {
          await this.readJSON(await fetch(reviewUrl, {
            method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({note: note.value, stage: stage.value})
          }));
          saved.textContent = '已保存在本机。';
          document.dispatchEvent(new Event('roundmind:review-saved'));
        } catch {
          saved.textContent = '保存失败，请先复制笔记后重试。';
        } finally {
          note.disabled = stage.disabled = save.disabled = false;
        }
      };
      const changed = () => { saved.textContent = '有未保存的修改。'; };
      note.oninput = changed;
      stage.onchange = changed;
      review.append(noteLabel, stageLabel, save, saved);
      actions.append(review);
    }
  }
}
