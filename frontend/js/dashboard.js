//search is open to anyone so the demo works without an account; the token is
//sent when present so logged-in requests still carry it
const token = localStorage.getItem('token');

// Populate sidebar user info
const userName  = localStorage.getItem('userName')  || 'Guest';
const userEmail = localStorage.getItem('userEmail') || '';
document.getElementById('user-name').textContent  = userName;
document.getElementById('user-email').textContent = userEmail;
document.getElementById('user-avatar').textContent = userName.charAt(0).toUpperCase();

// Logout
document.getElementById('logout-btn').addEventListener('click', function () {
    ['token','userId','userEmail','userName'].forEach(k => localStorage.removeItem(k));
    window.location.href = 'index.html';
});

// Upload elements
const uploadZone    = document.getElementById('upload-zone');
const uploadPreview = document.getElementById('upload-preview');
const imageInput    = document.getElementById('image-input');
const previewImg    = document.getElementById('preview-img');
const browseBtn     = document.getElementById('browse-btn');
const clearBtn      = document.getElementById('clear-btn');
const searchBtn     = document.getElementById('search-btn');

browseBtn.addEventListener('click', () => imageInput.click());

//the picked, dropped or sample photo. A dropped file never reaches
//imageInput.files, so the search button can't read it from there.
let selectedFile = null;

imageInput.addEventListener('change', function () {
    if (this.files[0]) showPreview(this.files[0]);
});

document.querySelectorAll('.sample-btn').forEach(button => {
    button.addEventListener('click', async function () {
        try {
            const response = await fetch(button.dataset.sample);
            if (!response.ok) throw new Error(`sample photo: HTTP ${response.status}`);
            showPreview(new File([await response.blob()], 'sample.jpg', { type: 'image/jpeg' }));
            runSearch();
        } catch (error) {
            console.error(error);
            showSkeleton();
            showError('Could not load the sample photo. Try again, or upload your own.');
        }
    });
});

uploadZone.addEventListener('dragover', function (e) {
    e.preventDefault();
    uploadZone.classList.add('drag-over');
});
uploadZone.addEventListener('dragleave', () => uploadZone.classList.remove('drag-over'));
uploadZone.addEventListener('drop', function (e) {
    e.preventDefault();
    uploadZone.classList.remove('drag-over');
    const file = e.dataTransfer.files[0];
    if (file && file.type.startsWith('image/')) showPreview(file);
});

function showPreview(file) {
    //a new photo mid-search would sit next to the old photo's results
    if (searchBtn.disabled) return;
    selectedFile = file;
    const reader = new FileReader();
    reader.onload = function (e) {
        previewImg.src = e.target.result;
        uploadZone.style.display = 'none';
        uploadPreview.style.display = 'flex';
    };
    reader.readAsDataURL(file);
}

clearBtn.addEventListener('click', function () {
    imageInput.value = '';
    selectedFile = null;
    previewImg.src = '';
    uploadZone.style.display = 'flex';
    uploadPreview.style.display = 'none';
    hideSkeleton();
    document.getElementById('results-panel').style.display = 'none';
    document.getElementById('tips-panel').style.display = 'block';
});

// Skeleton helpers
function showSkeleton() {
    const panel = document.getElementById('results-panel');
    const tips  = document.getElementById('tips-panel');
    document.getElementById('skeleton-grid').style.display = 'grid';
    document.getElementById('results-grid').style.display  = 'none';
    panel.style.display = 'block';
    tips.style.display  = 'none';
}

function hideSkeleton() {
    document.getElementById('skeleton-grid').style.display = 'none';
    document.getElementById('results-grid').style.display  = 'grid';
}

function showError(message) {
    const errorBox = document.getElementById('search-error');
    hideSkeleton();
    document.getElementById('results-grid').innerHTML = '';
    errorBox.textContent = message;
    errorBox.style.display = 'block';
}

function setBusy(busy) {
    searchBtn.textContent = busy ? 'Searching...' : 'Find similar items';
    document.querySelectorAll('#search-btn, #clear-btn, .sample-btn')
        .forEach(button => { button.disabled = busy; });
}

searchBtn.addEventListener('click', runSearch);

async function runSearch() {
    const file = selectedFile;
    if (!file || searchBtn.disabled) return;

    const status = document.getElementById('search-status');
    const errorBox = document.getElementById('search-error');

    setBusy(true);
    status.textContent = '';
    errorBox.style.display = 'none';
    showSkeleton();
    //on a phone the results sit below the upload panel, off screen
    document.getElementById('results-panel').scrollIntoView({ behavior: 'smooth' });

    //the backend sleeps when idle, so say why a first search is slow
    const wakingTimer = setTimeout(() => {
        status.textContent = 'Waking the server. The first search after a quiet spell takes longer.';
    }, 4000);

    const formData = new FormData();
    formData.append('file', file);

    try {
        const response = await fetch(`${API_URL}/search`, {
            method: 'POST',
            headers: token ? { 'Authorization': `Bearer ${token}` } : {},
            body: formData
        });

        if (response.status === 401) { window.location.href = 'login.html'; return; }

        if (response.ok) {
            //  /search returns a bare array, not {results: [...]}
            showResults(await response.json());
        } else {
            //error bodies are not always JSON
            const data = await response.json().catch(() => ({}));
            showError(typeof data.detail === 'string'
                ? data.detail
                : `Search failed (HTTP ${response.status}). Try a JPEG or PNG photo.`);
        }
    } catch (error) {
        console.error(error);
        showError('Could not get an answer from the server. Check your connection, try a JPEG or PNG photo, or try again in a minute.');
    } finally {
        clearTimeout(wakingTimer);
        status.textContent = '';
        setBusy(false);
    }
}

function showResults(results) {
    const grid = document.getElementById('results-grid');
    grid.innerHTML = '';

    if (results.length === 0) {
        grid.innerHTML = '<p class="no-results">No similar items found. Try a different photo.</p>';
    } else {
        results.forEach(item => {
            const card = document.createElement('div');
            card.className = 'result-card card card-lift';
            card.innerHTML = `
                ${item.image_url ? `<img src="${item.image_url}" alt="${item.title || 'Item'}" onerror="this.style.display='none'">` : ''}
                <div class="result-info">
                    <h4>${item.title || 'Similar Item'}</h4>
                    <div class="result-price">${item.price ? '$' + item.price : 'Price unlisted'}</div>
                    <div class="result-source">${item.category ? item.category.replace(/_/g, ' ') : ''}</div>
                    <span class="matched-pill">
                        <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>
                        ${(item.score * 100).toFixed(1)}% match
                    </span>
                </div>
            `;
            grid.appendChild(card);
        });
    }
    hideSkeleton();
}
