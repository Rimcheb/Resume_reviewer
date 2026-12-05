// Soft countdown: the button unlocks after the minimum; the server checks it too.
const timer = document.getElementById("review-timer");
const button = timer.closest("form").querySelector("button[type=submit]");
const start = Date.now() - Number(timer.dataset.elapsed) * 1000;
const minimum = Number(timer.dataset.min), target = Number(timer.dataset.target);
function tick() {
    const seconds = (Date.now() - start) / 1000;
    button.disabled = seconds < minimum;
    if (seconds < minimum) {
        timer.textContent = `Post available in ${Math.ceil((minimum - seconds) / 60)} min. Aim for about ${target / 60} min.`;
    } else if (seconds < target) {
        timer.textContent = `About ${Math.ceil((target - seconds) / 60)} min left of the ${target / 60}-minute target.`;
    } else {
        timer.textContent = `${target / 60}-minute target reached. Keep going for a deep review, or post when ready.`;
    }
}
tick();
setInterval(tick, 15000);
