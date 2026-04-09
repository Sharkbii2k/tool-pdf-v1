
const filesInput = document.getElementById('files');
const fileList = document.getElementById('fileList');
const processBtn = document.getElementById('processBtn');
const progressWrap = document.getElementById('progressWrap');
const progressBar = document.getElementById('progressBar');
const progressText = document.getElementById('progressText');
const progressPercent = document.getElementById('progressPercent');
const resultCard = document.getElementById('resultCard');
const dropzone = document.getElementById('dropzone');

function formatSize(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function renderFiles() {
  const files = Array.from(filesInput.files || []);
  fileList.innerHTML = '';
  files.forEach((file, index) => {
    const div = document.createElement('div');
    div.className = 'file-chip';
    div.innerHTML = `<span>${index + 1}. ${file.name}</span><small>${formatSize(file.size)}</small>`;
    fileList.appendChild(div);
  });
}

filesInput.addEventListener('change', renderFiles);

['dragenter', 'dragover'].forEach(evt => {
  dropzone.addEventListener(evt, e => {
    e.preventDefault();
    dropzone.style.borderColor = 'rgba(125,211,252,0.85)';
  });
});
['dragleave', 'drop'].forEach(evt => {
  dropzone.addEventListener(evt, e => {
    e.preventDefault();
    dropzone.style.borderColor = 'rgba(255,255,255,0.25)';
  });
});
dropzone.addEventListener('drop', e => {
  const dt = new DataTransfer();
  Array.from(e.dataTransfer.files)
    .filter(file => file.name.toLowerCase().endsWith('.pdf'))
    .forEach(file => dt.items.add(file));
  filesInput.files = dt.files;
  renderFiles();
});

function setProgress(percent, text) {
  progressWrap.classList.remove('hidden');
  progressBar.style.width = `${percent}%`;
  progressPercent.textContent = `${percent}%`;
  progressText.textContent = text;
}

processBtn.addEventListener('click', async () => {
  const files = Array.from(filesInput.files || []);
  if (!files.length) {
    alert('Hãy chọn file PDF.');
    return;
  }

  resultCard.classList.add('hidden');
  processBtn.disabled = true;
  setProgress(8, 'Đang chuẩn bị upload...');

  const formData = new FormData();
  files.forEach(file => formData.append('files', file));

  let timer;
  try {
    const fakeSteps = [18, 30, 42, 55, 68, 80, 90, 96];
    let stepIndex = 0;
    timer = setInterval(() => {
      if (stepIndex < fakeSteps.length) {
        setProgress(fakeSteps[stepIndex], `Đang xử lý nhóm ${stepIndex + 1}...`);
        stepIndex += 1;
      }
    }, 650);

    const response = await fetch('/api/process', { method: 'POST', body: formData });
    const data = await response.json();
    clearInterval(timer);

    if (!response.ok) {
      throw new Error(data.detail || 'Có lỗi xảy ra.');
    }

    setProgress(100, 'Hoàn tất');
    resultCard.classList.remove('hidden');
    resultCard.innerHTML = `
      <h3>Xử lý thành công</h3>
      <p><strong>${data.total_orders}</strong> đơn · ETA gốc: <strong>${data.reference_eta}</strong> · ${data.chunks} lượt quấn chiếu</p>
      <div class="stats">
        <div class="stat-box"><strong>${data.categories.CPT}</strong><span>CPT</span></div>
        <div class="stat-box"><strong>${data.categories.OP}</strong><span>OP</span></div>
        <div class="stat-box"><strong>${data.categories.JOB}</strong><span>JOB</span></div>
      </div>
      <a class="download-btn" href="${data.download_url}">Tải file ZIP</a>
    `;
  } catch (error) {
    if (timer) clearInterval(timer);
    setProgress(0, 'Lỗi xử lý');
    alert(error.message || 'Có lỗi xảy ra.');
  } finally {
    processBtn.disabled = false;
  }
});
