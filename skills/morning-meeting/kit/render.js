// deckRender(record): the meeting's slides from a frozen record. Inlined into meeting.html (and so into Builder's Preview).
// record = {date:'YYYY-MM-DD', title, host, slides:[{type:'text', title, text} | {type:'picture', src, alt} | {type:'video', youtube}]}
// Text goes in with textContent only. In Preview (window.DECK_PREVIEW) a video is its thumbnail and a link, never a player.
window.deckRender = record => {
  const stage = document.getElementById('stage');
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const ytId = v => (String(v || '').match(/(?:youtu\.be\/|[?&]v=|\/embed\/|\/shorts\/|^)([\w-]{11})(?:[?&#/]|$)/) || [])[1];
  const https = u => { try { return new URL(u).protocol === 'https:' ? u : ''; } catch { return ''; } };
  stage.replaceChildren();
  for (const s of record.slides || []) {
    let sec = el('section');
    if (s.type === 'picture' && https(s.src)) {
      sec.className = 'photo fit';
      const img = el('img'); img.src = https(s.src); img.alt = s.alt || ''; sec.append(img);
    } else if (s.type === 'video' && ytId(s.youtube)) {
      const id = ytId(s.youtube);
      if (window.DECK_PREVIEW) {
        sec.className = 'photo fit';
        const img = el('img'); img.src = `https://i.ytimg.com/vi/${id}/hqdefault.jpg`; img.alt = 'Video thumbnail';
        const label = el('h2', 'label'), span = el('span'), a = el('a', '', 'Open on YouTube');
        a.href = 'https://www.youtube.com/watch?v=' + id; a.target = '_blank'; a.rel = 'noreferrer noopener';
        span.append(a); label.append(span); sec.append(img, label);
      } else {
        sec.className = 'photo';
        const f = el('iframe'); f.title = s.title || 'Video';
        f.dataset.src = `https://www.youtube-nocookie.com/embed/${id}?rel=0&playsinline=1`;
        f.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
        if (s.advance) f.dataset.advance = '';
        sec.append(f);
      }
    } else {
      sec.className = 'center';
      sec.append(el('h1', '', s.title || ''));
      for (const line of String(s.text || '').split('\n').filter(Boolean)) sec.append(el('p', 'muted', line));
    }
    stage.append(sec);
  }
};
