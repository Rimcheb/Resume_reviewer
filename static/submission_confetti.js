const confetti = document.querySelector("#submission-confetti");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

if (reducedMotion.matches) {
    confetti.remove();
} else {
    const colors = ["#0867ce", "#62aef4", "#8b76e6", "#29a899"];
    const shapes = [
        { width: "4px", height: "12px" },
        { width: "7px", height: "7px", borderRadius: "1px" },
        { width: "5px", height: "5px", borderRadius: "50%" },
        { width: "5px", height: "13px", clipPath: "polygon(0 0, 70% 0, 100% 34%, 50% 66%, 100% 100%, 35% 100%, 0 70%, 40% 35%)" },
    ];
    const spread = Math.min(window.innerWidth * 0.19, 205);
    const waves = [0, 450, 900, 1400, 1900, 2400, 2950];
    const animations = [];

    for (const wave of waves) {
        for (const direction of [-1, 1]) {
            for (let index = 0; index < 8; index++) {
                const piece = document.createElement("span");
                Object.assign(piece.style, shapes[index % shapes.length], {
                    backgroundColor: colors[Math.floor(Math.random() * colors.length)],
                    top: 'clamp(8rem, 26vh, 14rem)',
                    left: direction === 1 ? "10%" : "90%",
                });
                confetti.append(piece);

                const drift = (Math.random() * 1.25 - 0.3) * spread * direction;
                const rise = 25 + Math.random() * 95;
                const fall = 100 + Math.random() * 170;
                const spin = (180 + Math.random() * 420) * direction;
                animations.push(piece.animate([
                    { transform: "translate(0, 0) rotate(0deg)", opacity: 0 },
                    { transform: `translate(${drift * 0.55}px, ${-rise}px) rotate(${spin * 0.35}deg)`, opacity: 0.9, offset: 0.33 },
                    { opacity: 0.65, offset: 0.7 },
                    { transform: `translate(${drift}px, ${fall}px) rotate(${spin}deg)`, opacity: 0 },
                ], {
                    delay: wave + Math.random() * 330,
                    duration: 950 + Math.random() * 300,
                }));
            }
        }
    }

    function clearConfetti() {
        for (const animation of animations) {
            animation.cancel();
        }
        confetti.remove();
        reducedMotion.removeEventListener("change", clearConfetti);
        window.removeEventListener("pagehide", clearConfetti);
    }

    reducedMotion.addEventListener("change", clearConfetti);
    window.addEventListener("pagehide", clearConfetti);
    Promise.allSettled(animations.map(animation => animation.finished)).then(clearConfetti);
}
