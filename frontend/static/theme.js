// Light or dark, for both pages. Follows the device until someone picks one. Loaded in <head>, so the page never flashes.
(() => {
  const device = matchMedia('(prefers-color-scheme: dark)'), root = document.documentElement;
  let picked = null;
  try { picked = localStorage.getItem('bs_theme'); } catch { /* private mode: follow the device */ }
  const show = () => {
    root.dataset.theme = ['light', 'dark'].includes(picked) ? picked : device.matches ? 'dark' : 'light';
    const bar = document.querySelector('meta[name="theme-color"]');
    if (bar) bar.content = root.dataset.theme === 'dark' ? '#000000' : '#fcfcfc';
    dispatchEvent(new Event('theme'));
  };
  window.flipTheme = () => {
    picked = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('bs_theme', picked); } catch { /* works until the page closes */ }
    show();
  };
  device.addEventListener('change', show);
  show();
})();
