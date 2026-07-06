// -----------------------------------------------------------------------
// YouTube Video Splitter - frontend logic
// -----------------------------------------------------------------------

const urlInput = document.getElementById("urlInput");
const previewBtn = document.getElementById("previewBtn");
const previewBox = document.getElementById("previewBox");
const previewThumb = document.getElementById("previewThumb");
const previewTitle = document.getElementById("previewTitle");
const previewMeta = document.getElementById("previewMeta");
const previewClipEstimate = document.getElementById("previewClipEstimate");

const clipLengthSelect = document.getElementById("clipLength");
const customLengthInput = document.getElementById("customLength");
const qualitySelect = document.getElementById("quality");
const namingModeSelect = document.getElementById("namingMode");

const processBtn = document.getElementById("processBtn");
const progressCard = document.getElementById("progressCard");
const statusText = document.getElementById("statusText");
const percentText = document.getElementById("percentText");
const progressBar = document.getElementById("progressBar");
const errorBox = document.getElementById("errorBox");

const resultsSection = document.getElementById("resultsSection");
const clipsGrid = document.getElementById("clipsGrid");
const downloadZipBtn = document.getElementById("downloadZipBtn");

let currentJobId = null;
let pollTimer = null;
let lastKnownDuration = 0;

function getClipLength() {
  if (clipLengthSelect.value === "custom") {
    return parseInt(customLengthInput.value || "60", 10);
  }
  return parseInt(clipLengthSelect.value, 10);
}

function updateClipEstimate() {
  if (!lastKnownDuration) return;
  const len = getClipLength();
  if (!len || len <= 0) return;
  const count = Math.ceil(lastKnownDuration / len);
  previewClipEstimate.textContent = `Estimated clips: ${count}`;
}

clipLengthSelect.addEventListener("change", () => {
  customLengthInput.classList.toggle("d-none", clipLengthSelect.value !== "custom");
  updateClipEstimate();
});
customLengthInput.addEventListener("input", updateClipEstimate);

function showError(msg) {
  errorBox.textContent = msg;
  errorBox.classList.remove("d-none");
}
function hideError() {
  errorBox.classList.add("d-none");
}

// ---- Preview -------------------------------------------------------------
previewBtn.addEventListener("click", async () => {
  hideError();
  const url = urlInput.value.trim();
  if (!url) {
    showError("Please paste a YouTube URL first.");
    return;
  }
  previewBtn.disabled = true;
  previewBtn.innerHTML = `<span class="spinner-border spinner-border-sm"></span>`;
  try {
    const res = await fetch("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    if (!res.ok) {
      showError(data.error || "Could not preview this video.");
      return;
    }
    previewThumb.src = data.thumbnail || "";
    previewTitle.textContent = data.title || "Untitled";
    const views = data.views ? `${data.views.toLocaleString()} views` : "";
    previewMeta.textContent = [data.uploader, data.duration, views].filter(Boolean).join(" • ");
    lastKnownDuration = data.duration_seconds || 0;
    updateClipEstimate();
    previewBox.classList.remove("d-none");
  } catch (e) {
    showError("Network error while fetching preview.");
  } finally {
    previewBtn.disabled = false;
    previewBtn.innerHTML = `<i class="bi bi-eye"></i> Preview`;
  }
});

// ---- Start processing ------------------------------------------------------
processBtn.addEventListener("click", async () => {
  hideError();
  resultsSection.classList.add("d-none");
  clipsGrid.innerHTML = "";

  const url = urlInput.value.trim();
  if (!url) {
    showError("Please paste a YouTube URL first.");
    return;
  }
  const clipLength = getClipLength();
  if (!clipLength || clipLength < 5) {
    showError("Please choose a valid clip length.");
    return;
  }

  processBtn.disabled = true;
  progressCard.classList.remove("d-none");
  setProgress(0, "Starting...", "queued");

  try {
    const res = await fetch("/api/process", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url,
        clip_length: clipLength,
        quality: qualitySelect.value,
        naming_mode: namingModeSelect.value,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      showError(data.error || "Could not start processing.");
      processBtn.disabled = false;
      progressCard.classList.add("d-none");
      return;
    }
    currentJobId = data.job_id;
    pollStatus();
  } catch (e) {
    showError("Network error while starting the job.");
    processBtn.disabled = false;
  }
});

function setProgress(percent, message, status) {
  progressBar.style.width = `${percent}%`;
  percentText.textContent = `${percent}%`;
  const icon = status === "done"
    ? `<i class="bi bi-check-circle-fill text-success me-2"></i>`
    : `<span class="spinner-border spinner-border-sm me-2"></span>`;
  statusText.innerHTML = `${icon}${message}`;
}

function pollStatus() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const res = await fetch(`/api/status/${currentJobId}`);
      const job = await res.json();
      if (!res.ok) {
        clearInterval(pollTimer);
        showError(job.error || "Job not found.");
        processBtn.disabled = false;
        return;
      }
      setProgress(job.percent, job.message, job.status);

      if (job.status === "done") {
        clearInterval(pollTimer);
        processBtn.disabled = false;
        renderClips(job.clips);
      } else if (job.status === "error") {
        clearInterval(pollTimer);
        processBtn.disabled = false;
        showError(job.error || "Something went wrong.");
        progressCard.classList.add("d-none");
      }
    } catch (e) {
      clearInterval(pollTimer);
      showError("Lost connection while checking progress.");
      processBtn.disabled = false;
    }
  }, 1200);
}

function renderClips(clips) {
  clipsGrid.innerHTML = "";
  clips.forEach((clip) => {
    const col = document.createElement("div");
    col.className = "col-md-4 col-sm-6";
    col.innerHTML = `
      <div class="clip-card h-100 d-flex flex-column justify-content-between">
        <div>
          <div class="clip-name mb-1"><i class="bi bi-film"></i> ${clip.name}</div>
          <div class="text-secondary small mb-1"><i class="bi bi-clock"></i> ${clip.duration}</div>
          <div class="text-secondary small mb-3"><i class="bi bi-hdd"></i> ${clip.size}</div>
        </div>
        <a href="${clip.url}" class="btn btn-outline-light btn-sm w-100">
          <i class="bi bi-download"></i> Download
        </a>
      </div>
    `;
    clipsGrid.appendChild(col);
  });
  resultsSection.classList.remove("d-none");
}

downloadZipBtn.addEventListener("click", () => {
  if (!currentJobId) return;
  window.location.href = `/download/zip/${currentJobId}`;
});
