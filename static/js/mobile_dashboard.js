(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const list = byId('project-list');
  const status = byId('project-status');
  const retry = byId('project-retry');
  const search = byId('project-search');
  let cards = [];
  let pending;

  function showStatus(message) {
    status.textContent = message;
    status.hidden = !message;
  }

  function filterProjects() {
    const query = search.value.trim().toLocaleLowerCase('de');
    let count = 0;
    for (const { element, text } of cards) {
      element.hidden = !text.includes(query);
      if (!element.hidden) count++;
    }
    showStatus(count ? '' : cards.length ? 'Kein Projekt passt zu deiner Suche.' : 'Noch keine Projekte. Lege dein erstes Projekt an und starte hier.');
  }

  function projectCard(item) {
    const id = String(item.public_id || item.projectId || item.id || '').trim();
    if (!id) return null;
    const title = String(item.title || item.name || 'Unbenanntes Projekt');
    const subtitle = String(item.subtitle || 'Projekt öffnen');
    const element = document.createElement('li');
    const link = document.createElement('a');
    link.className = 'project-card';
    // Build local links from identity, never navigate to an API-supplied URL.
    link.href = `/project=${encodeURIComponent(id)}?allow_embed=1&client_source=mobile`;
    const symbol = document.createElement('span');
    symbol.className = 'project-symbol';
    symbol.setAttribute('aria-hidden', 'true');
    symbol.textContent = '⌂';
    const copy = document.createElement('span');
    copy.className = 'project-copy';
    const name = document.createElement('strong');
    name.textContent = title;
    const address = document.createElement('small');
    address.textContent = subtitle;
    copy.append(name, address);
    const arrow = document.createElement('span');
    arrow.className = 'project-arrow';
    arrow.setAttribute('aria-hidden', 'true');
    arrow.textContent = '›';
    link.append(symbol, copy, arrow);
    element.append(link);
    return { element, text: `${title} ${subtitle}`.toLocaleLowerCase('de') };
  }

  async function loadProjects() {
    if (pending) return;
    const controller = new AbortController();
    pending = controller;
    const timeout = setTimeout(() => controller.abort(), 12000);
    retry.hidden = true;
    byId('project-search-label').hidden = true;
    byId('project-count').hidden = true;
    byId('project-limit').hidden = true;
    list.replaceChildren();
    list.setAttribute('aria-busy', 'true');
    cards = [];
    showStatus('Projekte werden geladen …');
    try {
      const response = await fetch('/ui/projects/sidebar.json', {
        credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
        headers: { Accept: 'application/json' },
      });
      if (!response.ok) throw new Error('projects_unavailable');
      const data = await response.json();
      if (data.ok !== true || !Array.isArray(data.items)) throw new Error('invalid_projects');
      cards = data.items.filter(item => item && typeof item === 'object').map(projectCard).filter(Boolean);
      const fragment = document.createDocumentFragment();
      for (const card of cards) fragment.append(card.element);
      list.append(fragment);
      byId('project-count').textContent = String(cards.length);
      byId('project-count').hidden = false;
      byId('project-search-label').hidden = cards.length === 0;
      byId('project-limit').hidden = cards.length < 200;
      filterProjects();
    } catch (_) {
      showStatus('Deine Projekte konnten nicht geladen werden. Prüfe deine Verbindung und versuche es erneut.');
      retry.hidden = false;
    } finally {
      clearTimeout(timeout);
      list.setAttribute('aria-busy', 'false');
      pending = null;
    }
  }

  search.addEventListener('input', filterProjects);
  retry.addEventListener('click', loadProjects);
  byId('scan-button').addEventListener('click', () => byId('scan-info').showModal());
  window.addEventListener('pagehide', () => pending?.abort());
  // A back navigation must refresh membership and projects created meanwhile.
  window.addEventListener('pageshow', event => { if (event.persisted) void loadProjects(); });
  void loadProjects();
})();
