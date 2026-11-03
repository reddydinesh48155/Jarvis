(function () {
  if (window.__playwright_highlight_installed) return;
  window.__playwright_highlight_installed = true;

  window.addEventListener("DOMContentLoaded", () => {
    // 1. Mouse cursor dot
    const dot = document.createElement("div");
    dot.id = "__pw_mouse_dot";
    dot.style.position = "fixed";
    dot.style.width = "18px";
    dot.style.height = "18px";
    dot.style.backgroundColor = "rgba(239, 68, 68, 0.85)";
    dot.style.border = "2px solid #ffffff";
    dot.style.borderRadius = "50%";
    dot.style.pointerEvents = "none";
    dot.style.zIndex = "2147483647";
    dot.style.transform = "translate(-50%, -50%)";
    dot.style.boxShadow = "0 0 8px rgba(0, 0, 0, 0.4)";
    dot.style.display = "none";
    document.body.appendChild(dot);

    window.addEventListener("mousemove", (e) => {
      dot.style.display = "block";
      dot.style.left = e.clientX + "px";
      dot.style.top = e.clientY + "px";
    });

    // 2. Click ripple
    window.addEventListener("click", (e) => {
      const ripple = document.createElement("div");
      ripple.style.position = "fixed";
      ripple.style.left = e.clientX + "px";
      ripple.style.top = e.clientY + "px";
      ripple.style.width = "40px";
      ripple.style.height = "40px";
      ripple.style.borderRadius = "50%";
      ripple.style.border = "3px solid #ef4444";
      ripple.style.backgroundColor = "rgba(239, 68, 68, 0.25)";
      ripple.style.pointerEvents = "none";
      ripple.style.zIndex = "2147483646";
      ripple.style.transform = "translate(-50%, -50%) scale(0.2)";
      ripple.style.transition = "transform 0.4s ease-out, opacity 0.4s ease-out";
      document.body.appendChild(ripple);

      requestAnimationFrame(() => {
        ripple.style.transform = "translate(-50%, -50%) scale(1.5)";
        ripple.style.opacity = "0";
      });

      setTimeout(() => {
        ripple.remove();
      }, 450);
    });

    // 3. Yellow outline on focused / active elements
    let lastFocused = null;
    document.addEventListener(
      "focusin",
      (e) => {
        if (lastFocused && lastFocused !== e.target) {
          lastFocused.style.outline = "";
          lastFocused.style.outlineOffset = "";
        }
        if (e.target && e.target.style) {
          e.target.style.outline = "3px solid #eab308";
          e.target.style.outlineOffset = "2px";
          lastFocused = e.target;
        }
      },
      true
    );

    document.addEventListener(
      "focusout",
      (e) => {
        if (e.target && e.target.style) {
          e.target.style.outline = "";
          e.target.style.outlineOffset = "";
        }
      },
      true
    );
  });
})();

