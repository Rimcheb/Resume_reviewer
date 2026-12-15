// Soft countdown: the button unlocks after the minimum; the server checks it too.
const timer = document.getElementById("review-timer");
const button = timer.closest("form").querySelector("button[type=submit]");
const start = Date.now() - Number(timer.dataset.elapsed) * 1000;
const minimum = Number(timer.dataset.min), target = Number(timer.dataset.target);
const refreshMs = 15000;
function tick() {
    const elapsedMs = Date.now() - start;
    const seconds = elapsedMs / 1000;
    const minRemainingMs = minimum * 1000 - elapsedMs;
    button.disabled = minRemainingMs > 0;
    let message;
    if (button.disabled) {
        message = `Post available in ${Math.ceil(minRemainingMs / 60000)} min. Aim for about ${target / 60} min.`;
    } else if (seconds < target) {
        message = `About ${Math.ceil((target - seconds) / 60)} min left of the ${target / 60}-minute target.`;
    } else {
        message = `${target / 60}-minute target reached. Keep going for a deep review, or post when ready.`;
    }
    if (timer.textContent !== message) {
        timer.textContent = message;
    }
    const delay = button.disabled ? Math.min(minRemainingMs, refreshMs) : refreshMs;
    setTimeout(tick, delay);
}
tick();
