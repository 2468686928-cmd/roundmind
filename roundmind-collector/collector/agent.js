(() => {
  const $ = id => document.getElementById(id);
  const levels = [
    {name: '快速', effort: 'low', tokens: 1200, help: '较短回答，优先速度'},
    {name: '标准', effort: 'medium', tokens: 2400, help: '平衡速度与推理深度'},
    {name: '深度', effort: 'high', tokens: 4800, help: '更充分推理，响应时间可能更长'},
  ];
  const storageKey = 'roundmind.agent.settings.v1';
  const conversation = [];
  const messages = $('agent-messages');
  const status = (text, error = false) => {
    $('agent-status').textContent = text;
    $('agent-status').dataset.state = error ? 'error' : 'ok';
  };
  const connection = (text, error = false) => {
    $('agent-connection').textContent = text;
    $('agent-connection').dataset.state = error ? 'error' : 'ok';
  };
  function readSettings() {
    return {base: $('agent-base').value.trim().replace(/\/$/, ''), model: $('agent-model').value.trim(), key: $('agent-key').value.trim(), level: Number($('agent-level').value)};
  }
  function save() {
    const value = readSettings();
    localStorage.setItem(storageKey, JSON.stringify(value));
    connection(value.key ? '设置已保存在本机。' : '请输入 API Key 后保存。', !value.key);
  }
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || '{}');
    $('agent-base').value = saved.base || '';
    $('agent-model').value = saved.model || 'deepseek-v4.1-flash';
    $('agent-key').value = saved.key || '';
    $('agent-level').value = String([0, 1, 2].includes(saved.level) ? saved.level : 1);
  } catch { $('agent-model').value = 'deepseek-v4.1-flash'; }
  function updateLevel() {
    const level = levels[Number($('agent-level').value)] || levels[1];
    $('agent-level-label').textContent = level.name;
    $('agent-level-help').textContent = level.help;
  }
  updateLevel();
  $('agent-level').addEventListener('input', updateLevel);
  $('agent-save').addEventListener('click', save);
  $('agent-clear').addEventListener('click', () => {
    $('agent-key').value = '';
    const current = readSettings();
    localStorage.setItem(storageKey, JSON.stringify({...current, key: ''}));
    connection('已从本机存储清除 API Key。');
  });
  if (!$('agent-key').value) connection('首次使用：填写中转站地址、模型名和 API Key，然后保存。');
  else connection('已读取本机设置。');

  function addMessage(role, text) {
    const node = document.createElement('div');
    node.className = `agent-message ${role}`;
    node.textContent = text;
    messages.append(node);
    messages.scrollTop = messages.scrollHeight;
    return node;
  }
  async function send() {
    const input = $('agent-input');
    const prompt = input.value.trim();
    if (!prompt) return;
    const cfg = readSettings();
    if (!cfg.base || !cfg.model || !cfg.key) {
      connection('请先填写 Base URL、模型名称和 API Key，并保存设置。', true);
      return;
    }
    if (!/^https:\/\//i.test(cfg.base)) {
      connection('Base URL 必须使用 HTTPS。', true);
      return;
    }
    const level = levels[cfg.level] || levels[1];
    input.value = '';
    addMessage('user', prompt);
    conversation.push({role: 'user', content: prompt});
    const pending = addMessage('assistant', '正在连接模型…');
    $('agent-send').disabled = true;
    status('请求发送到你配置的模型中转站…');
    try {
      const response = await fetch(`${cfg.base}/chat/completions`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'Authorization': `Bearer ${cfg.key}`},
        body: JSON.stringify({model: cfg.model, messages: conversation, reasoning_effort: level.effort, max_tokens: level.tokens, stream: false}),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data?.error?.message || data?.message || `请求失败（HTTP ${response.status}）`);
      const answer = data?.choices?.[0]?.message?.content;
      if (typeof answer !== 'string' || !answer.trim()) throw new Error('接口响应中没有 choices[0].message.content；请确认中转站兼容 Chat Completions。');
      pending.textContent = answer;
      conversation.push({role: 'assistant', content: answer});
      status(`完成 · ${cfg.model} · ${level.name}`);
    } catch (error) {
      pending.textContent = `调用失败：${error.message}`;
      conversation.pop();
      status('请检查中转站地址、模型名、密钥、接口兼容性和 CORS 设置。', true);
    } finally {
      $('agent-send').disabled = false;
      messages.scrollTop = messages.scrollHeight;
    }
  }
  $('agent-send').addEventListener('click', send);
  $('agent-input').addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); send(); }
  });
})();
