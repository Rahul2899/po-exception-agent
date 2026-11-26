// Set the saved or system theme before the app paints (a file, not inline, so the CSP can stay script-src 'self').
try {
  var t = localStorage.getItem("plumbline-theme");
  if (!t) t = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.dataset.theme = t;
} catch (e) {}
    
