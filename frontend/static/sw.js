// Shows a notification when the server sends one, and opens the page when it is tapped. It keeps no copy of the site.
addEventListener('install', () => skipWaiting());
addEventListener('activate', (e) => e.waitUntil(clients.claim()));
addEventListener('push', (e) => {
  let m = {}; try { m = e.data.json(); } catch { /* the default text below */ }
  e.waitUntil(registration.showNotification(m.title || 'Breakout Signal', { body: m.body || 'Open the page to see what is new.', tag: m.tag || 'news', renotify: true, icon: '/static/icon-192.png', badge: '/static/badge.png', data: m.url || '/#signal' }));
});
addEventListener('notificationclick', (e) => {
  e.notification.close();
  const to = new URL(e.notification.data, location.origin).href;
  e.waitUntil((async () => {
    const [open] = await clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (!open) return clients.openWindow(to);
    open.postMessage({ go: to });      // the page is already open: show it, with new data
    return open.focus();
  })());
});
