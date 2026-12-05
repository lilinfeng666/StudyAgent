(() => {
  const $ = (selector) => document.querySelector(selector);
  const messagesEl = $('#messages');
  const pendingSlot = $('#pending-slot');
  const traceList = $('#trace-list');
  const dataTable = $('#data-table');
  const input = $('#message-input');
  const sendButton = $('#send-button');
  const composer = $('#composer');
  const modeChip = $('#mode-chip');

  const state = {
    sessionId: sessionStorage.getItem('studyagent-session') || crypto.randomUUID(),
    data: null,
    tab: 'assignments',
    busy: false,
  };
  sessionStorage.setItem('studyagent-session', state.sessionId);

  const escapeHtml = (value) => String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');

  const inline = (text) => escapeHtml(text)
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`(.+?)`/g, '<code>$1</code>');

  function renderMarkdown(text) {
    const lines = String(text).split('\n');
    const html = [];
    let index = 0;
    while (index < lines.length) {
      const line = lines[index];
      if (/^\s*\|/.test(line) && index + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[index + 1])) {
        const header = splitRow(line);
        index += 2;
        const rows = [];
        while (index < lines.length && /^\s*\|/.test(lines[index])) {
          rows.push(splitRow(lines[index]));
          index += 1;
        }
        html.push('<div class="table-scroll"><table><thead><tr>' +
          header.map((cell) => `<th>${inline(cell)}</th>`).join('') +
          '</tr></thead><tbody>' +
          rows.map((row) => '<tr>' + row.map((cell) => `<td>${inline(cell)}</td>`).join('') + '</tr>').join('') +
          '</tbody></table></div>');
        continue;
      }
      if (/^\s*[-*]\s+/.test(line)) {
        const items = [];
        while (index < lines.length && /^\s*[-*]\s+/.test(lines[index])) {
          items.push(lines[index].replace(/^\s*[-*]\s+/, ''));
          index += 1;
        }
        html.push('<ul>' + items.map((item) => `<li>${inline(item)}</li>`).join('') + '</ul>');
        continue;
      }
      if (line.trim() === '') {
        index += 1;
        continue;
      }
      const paragraph = [];
      while (index < lines.length && lines[index].trim() !== '' && !/^\s*[-*]\s+/.test(lines[index]) && !/^\s*\|/.test(lines[index])) {
        paragraph.push(lines[index]);
        index += 1;
      }
      html.push('<p>' + paragraph.map(inline).join('<br>') + '</p>');
    }
    return html.join('');
  }

  function splitRow(line) {
    return line.trim().replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim());
  }

  function appendMessage(role, text, extraClass = '') {
    const wrapper = document.createElement('div');
    wrapper.className = `message ${role} ${extraClass}`.trim();
    const avatar = document.createElement('div');
    avatar.className = 'avatar';
    avatar.setAttribute('aria-hidden', 'true');
    avatar.textContent = role === 'user' ? '你' : 'SA';
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.innerHTML = renderMarkdown(text);
    wrapper.append(avatar, bubble);
    messagesEl.append(wrapper);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return wrapper;
  }

  function setBusy(busy) {
    state.busy = busy;
    sendButton.disabled = busy;
    input.disabled = busy;
  }

  async function postJson(url, payload) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || `请求失败：HTTP ${response.status}`);
    return data;
  }

  async function sendMessage(text) {
    const message = String(text || '').trim();
    if (!message || state.busy) return;
    setBusy(true);
    pendingSlot.innerHTML = '';
    appendMessage('user', message);
    const typing = appendMessage('agent', '正在调用工具并核对数据…', 'typing');
    try {
      const data = await postJson('/api/chat', {
        session_id: state.sessionId,
        message,
      });
      typing.remove();
      appendMessage('agent', data.reply);
      appendTrace(data.trace || []);
      renderPending(data.pending);
      if (data.state) {
        state.data = data.state;
        renderData();
      }
      updateMode(data.mode);
    } catch (error) {
      typing.remove();
      appendMessage('agent', `请求失败：${error.message}`);
    } finally {
      setBusy(false);
      input.focus();
    }
  }

  function renderPending(pending) {
    pendingSlot.innerHTML = '';
    if (!pending) return;
    const preview = pending.preview;
    const card = document.createElement('div');
    card.className = 'pending-card';
    card.innerHTML = `
      <div class="pending-head">
        <strong>待确认的写入操作</strong>
        <span class="pending-tag">CONFIRM REQUIRED</span>
      </div>
      <div class="pending-grid">
        <div><span>标题</span><b>${escapeHtml(preview.title)}</b></div>
        <div><span>课程</span><b>${escapeHtml(preview.course)}</b></div>
        <div><span>截止</span><b>${escapeHtml(preview.due_at)}</b></div>
        <div><span>优先级</span><b>${escapeHtml(preview.priority)}</b></div>
      </div>
      <div class="pending-actions">
        <button type="button" class="confirm">确认创建</button>
        <button type="button" class="cancel">取消</button>
      </div>`;
    card.querySelector('.confirm').addEventListener('click', () => sendMessage('确认创建'));
    card.querySelector('.cancel').addEventListener('click', () => sendMessage('拒绝创建'));
    pendingSlot.append(card);
  }

  function traceSummary(entry) {
    if (entry.status === 'error') return entry.error || '工具执行失败';
    const result = entry.result || {};
    if (entry.tool === 'create_task') {
      if (result.status === 'created') return `已创建任务 #${result.task?.id}`;
      if (result.status === 'confirmation_required') return '参数已校验，等待用户确认，尚未写库';
      if (result.status === 'duplicate') return `检测到重复任务 #${result.existing?.id}`;
    }
    if (typeof result.count === 'number') return `返回 ${result.count} 条记录`;
    return '执行完成';
  }

  function appendTrace(entries) {
    if (!entries.length) return;
    const empty = traceList.querySelector('.empty-state');
    if (empty) empty.remove();
    entries.forEach((entry) => {
      const item = document.createElement('article');
      item.className = 'trace-item';
      const statusClass = entry.status || 'ok';
      item.innerHTML = `
        <div class="trace-top">
          <span class="trace-tool">${escapeHtml(entry.tool)}</span>
          <span class="trace-time">${entry.duration_ms} ms</span>
          <span class="trace-status ${escapeHtml(statusClass)}">${escapeHtml(entry.status)}</span>
        </div>
        <div class="trace-body">
          <div class="trace-args">${escapeHtml(JSON.stringify(entry.args))}</div>
          <div class="trace-summary ${entry.status === 'error' ? 'error' : ''}">${escapeHtml(traceSummary(entry))}</div>
          <details class="trace-detail">
            <summary>查看完整输入与输出</summary>
            <pre>${escapeHtml(JSON.stringify({ args: entry.args, result: entry.result, error: entry.error }, null, 2))}</pre>
          </details>
        </div>`;
      traceList.append(item);
    });
    traceList.scrollTop = traceList.scrollHeight;
  }

  function updateMode(mode) {
    modeChip.classList.toggle('is-llm', mode === 'llm');
    modeChip.innerHTML = mode === 'llm'
      ? '<i></i>LLM 工具调用模式'
      : '<i></i>本地演示模式';
  }

  function badge(text, kind) {
    return `<span class="badge ${kind}">${escapeHtml(text)}</span>`;
  }

  function renderData() {
    if (!state.data) return;
    const rows = state.tab === 'assignments' ? state.data.assignments : state.data.tasks;
    $('#tab-count').textContent = `${rows.length} 条`;
    if (!rows.length) {
      dataTable.innerHTML = '<p class="empty-state">暂无数据。</p>';
      return;
    }
    if (state.tab === 'assignments') {
      dataTable.innerHTML = `<table class="data-table">
        <thead><tr><th>课程</th><th>作业</th><th>截止</th><th>状态</th></tr></thead>
        <tbody>${rows.map((row) => `<tr>
          <td class="course">${escapeHtml(row.course)}</td>
          <td>${escapeHtml(row.title)}</td>
          <td>${escapeHtml(row.due_date)}</td>
          <td>${row.submitted ? badge('已提交', 'done') : badge('未提交', 'open')}</td>
        </tr>`).join('')}</tbody></table>`;
    } else {
      dataTable.innerHTML = `<table class="data-table">
        <thead><tr><th>任务</th><th>课程</th><th>截止</th><th>优先级</th><th>状态</th></tr></thead>
        <tbody>${rows.map((row) => `<tr>
          <td>${escapeHtml(row.title)}</td>
          <td class="course">${escapeHtml(row.course)}</td>
          <td>${escapeHtml(row.due_date)}</td>
          <td>${badge(row.priority, row.priority === '高' ? 'high' : row.priority === '中' ? 'mid' : 'low')}</td>
          <td>${row.status === '已完成' ? badge(row.status, 'done') : badge(row.status, 'open')}</td>
        </tr>`).join('')}</tbody></table>`;
    }
  }

  async function loadState() {
    try {
      const response = await fetch('/api/state');
      const data = await response.json();
      state.data = data;
      $('#base-date').textContent = data.base_date;
      updateMode(data.mode);
      renderData();
    } catch (error) {
      dataTable.innerHTML = `<p class="empty-state">数据库快照加载失败：${escapeHtml(error.message)}</p>`;
    }
  }

  async function resetDemo() {
    if (!window.confirm('将清空本会话并恢复附录 C 的初始数据，确定继续？')) return;
    try {
      const data = await postJson('/api/reset', { session_id: state.sessionId });
      state.sessionId = crypto.randomUUID();
      sessionStorage.setItem('studyagent-session', state.sessionId);
      messagesEl.innerHTML = '';
      appendMessage('agent', '演示已重置。数据库已恢复为附录 C 的初始样本，可以重新开始。');
      pendingSlot.innerHTML = '';
      traceList.innerHTML = '<p class="empty-state">发送消息后，这里会显示每次真实工具调用的参数、状态、耗时与返回结果。</p>';
      state.data = data;
      renderData();
    } catch (error) {
      window.alert(`重置失败：${error.message}`);
    }
  }

  composer.addEventListener('submit', (event) => {
    event.preventDefault();
    sendMessage(input.value);
    input.value = '';
    autoResize();
  });

  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      composer.requestSubmit();
    }
  });

  function autoResize() {
    input.style.height = 'auto';
    input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
  }
  input.addEventListener('input', autoResize);

  document.querySelectorAll('#suggestions button').forEach((button) => {
    button.addEventListener('click', () => sendMessage(button.dataset.prompt));
  });

  document.querySelectorAll('.tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach((item) => {
        item.classList.toggle('is-active', item === tab);
        item.setAttribute('aria-selected', String(item === tab));
      });
      state.tab = tab.dataset.tab;
      renderData();
    });
  });

  $('#clear-trace').addEventListener('click', () => {
    traceList.innerHTML = '<p class="empty-state">轨迹已清空。下一次消息会重新记录真实工具调用。</p>';
  });
  $('#refresh-data').addEventListener('click', loadState);
  $('#reset-button').addEventListener('click', resetDemo);

  loadState();
  input.focus();
})();
