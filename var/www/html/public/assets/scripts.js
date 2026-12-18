// Lightweight theme system (round 8). Runs immediately, NOT inside the
// DOMContentLoaded handler below, specifically so it executes before
// <body> is parsed/painted - this script tag loads synchronously in
// <head> on every page, so document.documentElement (<html>) already
// exists by the time this runs, but nothing has been drawn yet. That
// ordering is what avoids a flash of the default theme before
// switching to a saved one.
//
// 100% client-side and privacy-preserving by construction: the only
// state is one localStorage key, in this browser, on this device -
// there is no cookie, no server-side render branch, no account, and a
// choice made here can never affect what any other visitor sees. An
// invalid, missing, or inaccessible (private-browsing / storage
// disabled) value simply leaves no data-theme attribute set, which
// means the plain :root tokens in styles.css apply - the default
// PirateBox appearance is always the safe fallback, never a broken or
// blank page. See docs/OPERATIONAL-DECISIONS.md "Lightweight Theme
// System" for the full design.
var PIRATEBOX_THEMES = [
    'default', 'pirate', 'lowlight',
    'amethyst', 'rose', 'ocean', 'daylight', 'contrast',
    'terminal', 'amber', 'wired', 'sakura', 'nightsakura', 'fieldstation', 'mariner', 'neotokyo', 'cascadia', 'magi',
    'christmas'
];
// Separate, equally local preference (2026-12-04): "off" stops theme
// animations (e.g. Sakura's drifting petals). prefers-reduced-motion
// already stops them regardless of this setting (styles.css).
var PIRATEBOX_MOTION_KEY = 'piratebox_motion';
var PIRATEBOX_THEME_KEY = 'piratebox_theme';

// Seasonal default (2026-12-05): the server stamps <html
// data-season-theme="christmas"> in December (PirateBox's own clock and
// local zone - includes/season.php). It applies only when this browser
// has no saved choice; any explicit choice, "Default" included, wins.
function piratebox_effective_theme() {
    var saved = null;
    try {
        saved = localStorage.getItem(PIRATEBOX_THEME_KEY);
    } catch (e) {
        saved = null;
    }
    if (saved && PIRATEBOX_THEMES.indexOf(saved) !== -1) {
        return saved;
    }
    var seasonal = document.documentElement.getAttribute('data-season-theme');
    return (seasonal && PIRATEBOX_THEMES.indexOf(seasonal) !== -1) ? seasonal : 'default';
}

(function () {
    try {
        var t = piratebox_effective_theme();
        if (t !== 'default') {
            document.documentElement.setAttribute('data-theme', t);
        }
    } catch (e) {
        // Fall back to the default theme silently - never break the page
        // over a cosmetic preference.
    }
    try {
        if (localStorage.getItem(PIRATEBOX_MOTION_KEY) === 'off') {
            document.documentElement.setAttribute('data-motion', 'off');
        }
    } catch (e) {
        // Storage unavailable: animations follow the OS preference only.
    }
})();

document.addEventListener('DOMContentLoaded', function () {
    // Theme switcher (round 8) - the <select> itself is rendered by
    // includes/navbar.php (so its option labels go through the same
    // i18n as everything else in the navbar); this just syncs its
    // displayed value to whatever was applied above and wires changes
    // back into localStorage + the live data-theme attribute. No page
    // reload needed - the CSS custom properties re-cascade instantly.
    var themeSelect = document.getElementById('themeSelect');
    if (themeSelect) {
        // Show what is actually applied (saved choice, else the seasonal
        // default, else "default").
        var current = piratebox_effective_theme();
        themeSelect.value = current;

        themeSelect.addEventListener('change', function () {
            var choice = themeSelect.value;
            if (choice === '__gallery') {
                // "Preview all themes..." is a link, not a theme.
                themeSelect.value = document.documentElement.getAttribute('data-theme') || 'default';
                window.location.href = '/themes.php';
                return;
            }
            if (PIRATEBOX_THEMES.indexOf(choice) === -1) {
                choice = 'default';
            }
            if (choice === 'default') {
                document.documentElement.removeAttribute('data-theme');
            } else {
                document.documentElement.setAttribute('data-theme', choice);
            }
            try {
                localStorage.setItem(PIRATEBOX_THEME_KEY, choice);
            } catch (e) {
                // Can't persist (private browsing/storage disabled) - the
                // choice still applies for the rest of this page view,
                // it just won't be remembered on the next one.
            }
            var cards = document.querySelectorAll('[data-theme-card]');
            for (var i = 0; i < cards.length; i++) {
                cards[i].setAttribute('aria-current', cards[i].getAttribute('data-theme-card') === choice ? 'true' : 'false');
            }
        });

        // Themes page (/themes.php): "Use this theme" buttons drive the
        // same <select>, so there is exactly one code path that applies
        // and saves a theme.
        var useButtons = document.querySelectorAll('[data-theme-use]');
        for (var b = 0; b < useButtons.length; b++) {
            useButtons[b].addEventListener('click', function () {
                themeSelect.value = this.getAttribute('data-theme-use');
                themeSelect.dispatchEvent(new Event('change'));
            });
        }
        var cardsNow = document.querySelectorAll('[data-theme-card]');
        for (var c = 0; c < cardsNow.length; c++) {
            cardsNow[c].setAttribute('aria-current', cardsNow[c].getAttribute('data-theme-card') === current ? 'true' : 'false');
        }
    }

    var motionToggle = document.getElementById('motionToggle');
    if (motionToggle) {
        var syncMotion = function () {
            var off = document.documentElement.getAttribute('data-motion') === 'off';
            motionToggle.setAttribute('aria-pressed', off ? 'false' : 'true');
            motionToggle.textContent = off ? motionToggle.getAttribute('data-label-off') : motionToggle.getAttribute('data-label-on');
        };
        syncMotion();
        motionToggle.addEventListener('click', function () {
            var turnOff = document.documentElement.getAttribute('data-motion') !== 'off';
            if (turnOff) {
                document.documentElement.setAttribute('data-motion', 'off');
            } else {
                document.documentElement.removeAttribute('data-motion');
            }
            try {
                localStorage.setItem(PIRATEBOX_MOTION_KEY, turnOff ? 'off' : 'on');
            } catch (e) {
                // Not remembered, but applies for this page view.
            }
            syncMotion();
        });
    }

    // Username Persistence
    const nameInputs = document.querySelectorAll('input[name="name"]');
    const savedName = localStorage.getItem('piratebox_username');

    if (savedName) {
        nameInputs.forEach(input => input.value = savedName);
    }

    nameInputs.forEach(input => {
        input.addEventListener('input', (e) => localStorage.setItem('piratebox_username', e.target.value));
    });

    // Navbar toggle
    const toggler = document.querySelector('.navbar-toggler');
    const menu = document.querySelector('.navbar-menu');
    if (toggler && menu) {
        toggler.addEventListener('click', () => {
            menu.classList.toggle('active');
        });
    }

    // Upload Form Logic (index.php)
    // We select by enctype to specifically target the file upload form.
    // Submitted via XHR (instead of a plain form POST) purely so we can
    // show real upload progress (xhr.upload.onprogress) for what can be a
    // 120MB transfer over Wi-Fi - the actual request/response semantics
    // (redirect on success, HTML error page on failure) are unchanged
    // from what upload.php has always done.
    const uploadForm = document.querySelector('form[enctype="multipart/form-data"]');
    if (uploadForm) {
        const progressWrap = document.getElementById('upload-progress');
        const progressBar = document.getElementById('upload-progress-bar');
        const selectedFilename = document.getElementById('selected-filename');
        const uploadFileInput = uploadForm.querySelector('input[name="file"]');

        if (selectedFilename && uploadFileInput) {
            uploadFileInput.addEventListener('change', function () {
                selectedFilename.textContent = uploadFileInput.files.length > 0
                    ? uploadFileInput.files[0].name
                    : '';
            });
        }

        uploadForm.addEventListener('submit', function (e) {
            e.preventDefault();

            const btn = uploadForm.querySelector('button');
            const fileLabel = uploadForm.querySelector('label');
            const fileInput = uploadForm.querySelector('input[name="file"]');

            if (!fileInput || fileInput.files.length === 0) return;

            const maxSize = parseInt(fileInput.getAttribute('data-max-size'), 10);
            if (!isNaN(maxSize) && fileInput.files[0].size > maxSize) {
                alert('File is too large. Maximum size is ' + (maxSize / 1024 / 1024) + 'MiB.');
                return;
            }

            if (btn) {
                btn.disabled = true;
                btn.textContent = 'UPLOADING...';
                btn.classList.add('upload-animation');
            }
            if (fileInput) {
                fileInput.style.pointerEvents = 'none';
                fileInput.style.opacity = '0.5';
                fileInput.style.display = 'none';
                if (fileLabel) fileLabel.style.display = 'none';
            }
            if (progressWrap) progressWrap.hidden = false;

            const xhr = new XMLHttpRequest();
            xhr.open('POST', uploadForm.action, true);

            xhr.upload.addEventListener('progress', function (evt) {
                if (evt.lengthComputable && progressBar) {
                    progressBar.style.width = Math.round((evt.loaded / evt.total) * 100) + '%';
                }
            });

            xhr.addEventListener('load', function () {
                // upload.php redirects (302 -> followed by the browser's
                // XHR implementation) to "/" on success, and returns its
                // own HTML directly (still at upload.php, no redirect) on
                // any error - so responseURL tells us which happened
                // without needing to parse anything.
                const success = !/\/upload\.php(\?|$)/.test(xhr.responseURL);
                if (success) {
                    window.location.href = '/';
                } else {
                    // Show the server's actual error page/message rather
                    // than a generic one, then let the user try again.
                    document.open();
                    document.write(xhr.responseText);
                    document.close();
                }
            });

            xhr.addEventListener('error', function () {
                if (progressWrap) progressWrap.hidden = true;
                if (btn) {
                    btn.disabled = false;
                    btn.textContent = 'Upload';
                    btn.classList.remove('upload-animation');
                }
                if (fileInput) {
                    fileInput.style.pointerEvents = '';
                    fileInput.style.opacity = '';
                    fileInput.style.display = '';
                    if (fileLabel) fileLabel.style.display = '';
                }
                alert('Upload failed - network error. Please try again.');
            });

            xhr.send(new FormData(uploadForm));
        });
    }

    // File Search Logic (index.php)
    const searchInput = document.getElementById('fileSearch');
    if (searchInput) {
        searchInput.addEventListener('keyup', function () {
            const filter = searchInput.value.toLowerCase();
            const rows = document.querySelectorAll('table tbody tr');

            rows.forEach(row => {
                // Filter only if 3 or more characters, otherwise show all
                if (filter.length >= 3 && !row.textContent.toLowerCase().includes(filter)) {
                    row.style.display = "none";
                } else {
                    row.style.display = "";
                }
            });
        });
    }

    // File Sort Logic (index.php) - progressive enhancement: the table is
    // already server-rendered newest-first, so without JS (or before this
    // runs) it's still a perfectly usable, correctly-sorted list. This just
    // lets the visitor re-sort it client-side from the data-* attributes
    // already on each row - no extra request, no server round-trip.
    const fileTable = document.getElementById('file-table');
    const fileSortSelect = document.getElementById('fileSort');
    if (fileTable) {
        const tbody = fileTable.querySelector('tbody');

        function sortFiles(key, ascending) {
            const rows = Array.from(tbody.querySelectorAll('tr'));
            const dir = ascending ? 1 : -1;
            rows.sort((a, b) => {
                if (key === 'name') {
                    return dir * a.dataset.name.localeCompare(b.dataset.name);
                }
                return dir * (parseInt(a.dataset[key], 10) - parseInt(b.dataset[key], 10));
            });
            rows.forEach(row => tbody.appendChild(row));
        }

        function applySortMode(mode) {
            switch (mode) {
                case 'oldest': sortFiles('uploaded', true); break;
                case 'name': sortFiles('name', true); break;
                case 'size': sortFiles('size', false); break;
                case 'newest':
                default: sortFiles('uploaded', false); break;
            }
        }

        if (fileSortSelect) {
            fileSortSelect.addEventListener('change', () => applySortMode(fileSortSelect.value));
        }

        // Clicking (or, via keyboard, focusing + Enter/Space) a column
        // header sorts by that column too, matching the dropdown's
        // equivalent option.
        fileTable.querySelectorAll('th.sortable').forEach(th => {
            th.setAttribute('tabindex', '0');
            th.setAttribute('role', 'button');
            const activate = () => {
                const key = th.dataset.sortKey;
                const mode = key === 'uploaded' ? 'newest' : key;
                if (fileSortSelect) fileSortSelect.value = mode;
                applySortMode(mode);
            };
            th.addEventListener('click', activate);
            th.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    activate();
                }
            });
        });
    }

    // Message Character Count Logic (messages.php)
    const messageInput = document.querySelector('textarea[name="message"]');
    const charCountDisplay = document.getElementById('char-count');

    if (messageInput && charCountDisplay) {
        const maxLength = messageInput.getAttribute('maxlength');
        messageInput.addEventListener('input', function () {
            charCountDisplay.textContent = `${messageInput.value.length} / ${maxLength}`;
        });
    }

    // Guard against a double-click double-posting a logbook entry before
    // the page navigates away (messages.php is a plain synchronous form
    // submit, unlike chat's fetch-based one).
    const messageForm = document.getElementById('message-form');
    if (messageForm) {
        messageForm.addEventListener('submit', function () {
            // A disabled button can't be clicked again, so simply
            // disabling it here is enough to stop a double-submit - the
            // page navigates away shortly after anyway.
            const submitBtn = messageForm.querySelector('button[type="submit"]');
            if (submitBtn) submitBtn.disabled = true;
        });
    }

    // Message Time Formatting (messages.php)
    document.querySelectorAll('.message-time[data-timestamp]').forEach(el => {
        const date = new Date(parseInt(el.dataset.timestamp) * 1000);
        el.textContent = Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
    });

    // Chat Time Formatting (chat.php)
    document.querySelectorAll('.chat-timestamp[data-timestamp]').forEach(el => {
        const date = new Date(parseInt(el.dataset.timestamp) * 1000);
        el.textContent = Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
    });

    // File Time Formatting (index.php)
    document.querySelectorAll('.file-timestamp[data-timestamp]').forEach(el => {
        const date = new Date(parseInt(el.dataset.timestamp) * 1000);
        el.textContent = Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
    });

    // Chat Logic (chat.php)
    const chatList = document.getElementById('chat');
    const chatForm = document.getElementById('chat-form');

    if (chatList && chatForm) {
        // Chat Character Counter
        const chatInput = chatForm.querySelector('input[name="message"]');
        const chatCharCount = document.getElementById('char-count');
        const chatError = document.getElementById('chat-post-error');

        if (chatInput && chatCharCount) {
            const maxLength = chatInput.getAttribute('maxlength');
            chatInput.addEventListener('input', () => {
                chatCharCount.textContent = `${chatInput.value.length} / ${maxLength}`;
            });
        }

        chatForm.addEventListener('submit', async event => {
            const form = event.target;
            let name = form.name.value;
            const message = form.message.value;
            const csrf_token = form.csrf_token.value;

            event.preventDefault();

            if (name == "")
                name = "Anonymous";

            if (message == "")
                return;

            // Guard against a double-tap/double-click firing two POSTs
            // before the first completes (this form's submit is async, so
            // nothing else stops that).
            const sendBtn = chatForm.querySelector('button[type="submit"]');
            if (sendBtn) {
                if (sendBtn.disabled) return;
                sendBtn.disabled = true;
            }

            let response;
            try {
                response = await fetch(form.action, { method: "POST", body: new URLSearchParams({ name, message, csrf_token }) });
            } finally {
                if (sendBtn) sendBtn.disabled = false;
            }

            // Stage 24: chat.php now returns 507 if there isn't enough free
            // storage to save the message (see its matching comment). Only
            // render the message optimistically once the server has
            // actually confirmed the write - otherwise this would lie to
            // the sender about whether their message was saved, and the
            // message text they typed would be lost for nothing.
            if (!response.ok) {
                if (chatError) {
                    chatError.textContent = response.status === 507
                        ? 'Not enough free storage space is available to save this message right now. Please try again later, or let the PirateBox operator know storage is running low.'
                        : 'Your message could not be sent. Please try again.';
                    chatError.hidden = false;
                }
                return;
            }

            if (chatError) chatError.hidden = true;

            const template = chatList.querySelector("template");
            if (template) {
                chatList.querySelector(".empty-state")?.remove();
                const messageElement = template.content.cloneNode(true);
                const small = messageElement.querySelector("small");
                const contentSpan = messageElement.querySelector("span");

                small.textContent = "";
                const nameSpan = document.createElement("span");
                nameSpan.className = "chat-name";
                nameSpan.textContent = name;
                small.appendChild(nameSpan);
                small.appendChild(document.createTextNode(" ("));
                const timeSpan = document.createElement("span");
                timeSpan.className = "chat-timestamp";
                timeSpan.textContent = Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date());
                small.appendChild(timeSpan);
                small.appendChild(document.createTextNode("): "));
                contentSpan.textContent = message;
                chatList.append(messageElement);
                chatList.scrollTop = chatList.scrollHeight;
            }

            form.message.value = "";
            form.message.focus();

            if (chatCharCount && chatInput) {
                chatCharCount.textContent = `0 / ${chatInput.getAttribute('maxlength')}`;
            }
        });

        async function poll_for_new_chat() {
            try {
                const response = await fetch("/chat.php?fetch=1", { cache: "no-cache" });
                if (!response.ok) return;

                const chat = await response.json();
                const template = chatList.querySelector("template");
                if (!template) return;
                const messageTemplate = template.content.querySelector("li");

                const pixelDistanceFromListeBottom = chatList.scrollHeight - chatList.scrollTop - chatList.clientHeight;
                const scrollToBottom = (pixelDistanceFromListeBottom < 50);

                chatList.querySelectorAll("li.pending").forEach(li => li.remove());

                const lastMessageId = parseInt(chatList.dataset.lastMessageId ?? "-1");

                if (chat.length > 0) chatList.querySelector(".empty-state")?.remove();

                for (const msg of chat) {
                    if (msg.id > lastMessageId) {
                        const date = new Date(msg.timestamp * 1000);
                        const messageElement = messageTemplate.cloneNode(true);
                        messageElement.classList.remove("pending");
                        const small = messageElement.querySelector("small");
                        const contentSpan = messageElement.querySelector("span");

                        small.textContent = "";
                        const nameSpan = document.createElement("span");
                        nameSpan.className = "chat-name";
                        nameSpan.textContent = msg.name;
                        small.appendChild(nameSpan);
                        small.appendChild(document.createTextNode(" ("));
                        const timeSpan = document.createElement("span");
                        timeSpan.className = "chat-timestamp";
                        timeSpan.textContent = Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
                        small.appendChild(timeSpan);
                        small.appendChild(document.createTextNode("): "));
                        contentSpan.textContent = msg.message;
                        chatList.append(messageElement);
                        chatList.dataset.lastMessageId = msg.id;
                    }
                }

                Array.from(chatList.querySelectorAll("li")).slice(0, -1000).forEach(li => li.remove());

                if (scrollToBottom)
                    chatList.scrollTop = chatList.scrollHeight - chatList.clientHeight;
            } catch (e) {
                console.error("Chat polling error", e);
            }
        }

        poll_for_new_chat();
        setInterval(poll_for_new_chat, 1000);
    }

    // Navbar Badges Logic
    const badgeMessages = document.getElementById('badge-messages');
    const badgeChat = document.getElementById('badge-chat');
    const badgeBulletin = document.getElementById('badge-bulletin');

    const getMaxId = (items) => {
        if (!items || items.length === 0) return -1;
        return items.reduce((max, item) => Math.max(max, item.id), -1);
    };

    const updateBadges = async () => {
        const isMessagesPage = window.location.pathname.includes('messages.php');
        const isChatPage = window.location.pathname.includes('chat.php');
        const isBulletinPage = window.location.pathname.includes('bulletin.php');

        // Check Messages
        try {
            const res = await fetch('/messages.php?fetch=1');
            if (res.ok) {
                const messages = await res.json();
                const lastSeenId = parseInt(localStorage.getItem('piratebox_last_message_id') || '-1');
                const maxId = getMaxId(messages);

                if (isMessagesPage) {
                    localStorage.setItem('piratebox_last_message_id', maxId);
                    if (badgeMessages) badgeMessages.style.display = 'none';
                } else {
                    const unread = messages.filter(m => m.id > lastSeenId).length;
                    if (badgeMessages) {
                        badgeMessages.textContent = unread > 0 ? unread : '';
                        badgeMessages.style.display = unread > 0 ? 'inline-block' : 'none';
                    }
                }
            }
        } catch (e) { console.error(e); }

        // Check Chat
        try {
            const res = await fetch('/chat.php?fetch=1');
            if (res.ok) {
                const chats = await res.json();
                const lastSeenId = parseInt(localStorage.getItem('piratebox_last_chat_id') || '-1');
                const maxId = getMaxId(chats);

                if (isChatPage) {
                    localStorage.setItem('piratebox_last_chat_id', maxId);
                    if (badgeChat) badgeChat.style.display = 'none';
                } else {
                    const unread = chats.filter(c => c.id > lastSeenId).length;
                    if (badgeChat) {
                        badgeChat.textContent = unread > 0 ? unread : '';
                        badgeChat.style.display = unread > 0 ? 'inline-block' : 'none';
                    }
                }
            }
        } catch (e) { console.error(e); }

        // Check Bulletin Board
        try {
            const res = await fetch('/bulletin.php?fetch=1');
            if (res.ok) {
                const posts = await res.json();
                const lastSeenId = parseInt(localStorage.getItem('piratebox_last_bulletin_id') || '-1');
                const maxId = getMaxId(posts);

                if (isBulletinPage) {
                    localStorage.setItem('piratebox_last_bulletin_id', maxId);
                    if (badgeBulletin) badgeBulletin.style.display = 'none';
                } else {
                    const unread = posts.filter(p => p.id > lastSeenId).length;
                    if (badgeBulletin) {
                        badgeBulletin.textContent = unread > 0 ? unread : '';
                        badgeBulletin.style.display = unread > 0 ? 'inline-block' : 'none';
                    }
                }
            }
        } catch (e) { console.error(e); }
    };

    // Not on the HTTPS admin site: it serves only /admin/ and /assets/, so these
    // visitor endpoints would be redirected to plain HTTP and blocked as mixed
    // content. Paused while the tab is hidden (Pi 3 B+ request budget).
    if ((badgeMessages || badgeChat || badgeBulletin) && window.location.protocol !== 'https:') {
        updateBadges();
        setInterval(() => { if (!document.hidden) updateBadges(); }, 3000);
    }

    // Homepage clock (2026-12-04, includes/home_clock.php). Advances
    // the server's own reading by elapsed seconds from this browser's
    // timer - never reads the visitor's clock as the time itself - and
    // formats it in PirateBox's configured zone (Intl), falling back to
    // the server's fixed UTC offset if this browser lacks zone data.
    // No network requests: the page's own reading is the only source.
    const homeClock = document.getElementById('home-clock');
    if (homeClock) {
        const baseUnix = parseInt(homeClock.getAttribute('data-unix'), 10);
        const zone = homeClock.getAttribute('data-tz') || 'UTC';
        const fixedOffset = parseInt(homeClock.getAttribute('data-offset'), 10) || 0;
        const loadedAt = Date.now();
        const lang = document.documentElement.lang === 'es' ? 'es' : 'en-GB';
        let fmts = null;
        try {
            const mk = (o) => new Intl.DateTimeFormat(lang, Object.assign({ timeZone: zone }, o));
            fmts = {
                time: mk({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }),
                time_full: mk({ hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }),
                date_short: mk({ weekday: 'short', day: 'numeric', month: 'short' }),
                date_long: mk({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }),
                utc_date: new Intl.DateTimeFormat(lang, { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' }),
            };
        } catch (e) {
            fmts = null;
        }
        const pad = (n) => (n < 10 ? '0' : '') + n;
        const utcHms = (d) => pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes()) + ':' + pad(d.getUTCSeconds());
        const fields = homeClock.querySelectorAll('[data-clock]');
        const tick = function () {
            if (isNaN(baseUnix)) return;
            const elapsed = Math.max(0, Math.floor((Date.now() - loadedAt) / 1000));
            const t = new Date((baseUnix + elapsed) * 1000);
            const shifted = new Date(t.getTime() + fixedOffset * 1000);
            const values = {
                time: fmts ? fmts.time.format(t) : utcHms(shifted).slice(0, 5),
                time_full: fmts ? fmts.time_full.format(t) : utcHms(shifted),
                utc_time: utcHms(t),
            };
            if (fmts) {
                values.date_short = fmts.date_short.format(t).replace(',', '');
                values.date_long = fmts.date_long.format(t);
                values.utc_date = fmts.utc_date.format(t).replace(/,/g, '');
            }
            fields.forEach(function (el) {
                if (el.hasAttribute('data-offset-ms')) values.sat_time = utcHms(new Date(t.getTime() + parseInt(el.getAttribute('data-offset-ms'), 10)));
                const v = values[el.getAttribute('data-clock')];
                if (v !== undefined && el.textContent !== v) el.textContent = v;
            });
        };
        // Only the seconds in the open panel need 1 s ticks; the closed
        // summary shows minutes, so tick slowly when closed.
        let timer = null;
        const schedule = function () {
            if (timer) clearInterval(timer);
            timer = setInterval(tick, homeClock.open ? 1000 : 15000);
        };
        homeClock.addEventListener('toggle', function () { tick(); schedule(); });
        document.addEventListener('visibilitychange', function () { if (!document.hidden) tick(); });
        // Close on Escape (returning focus) or on a tap outside it.
        homeClock.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape' && homeClock.open) {
                homeClock.open = false;
                homeClock.querySelector('summary').focus();
            }
        });
        document.addEventListener('click', function (ev) {
            if (homeClock.open && !homeClock.contains(ev.target)) homeClock.open = false;
        });
        tick();
        schedule();
    }

    // Homepage power indicator (2026-12-03). Server-rendered first; this
    // only refreshes it. The server decides every state and returns the
    // finished, escaped HTML (includes/home_power.php) - nothing about
    // the telemetry is interpreted here. 30 s matches the status
    // helper's own cadence; polling stops while the tab is hidden. If
    // the box stops answering, say so rather than leaving an old battery
    // state on screen.
    const powerStatus = document.getElementById('power-status');
    const powerAnnounce = document.getElementById('power-status-announce');
    if (powerStatus) {
        const POWER_POLL_MS = 30000;
        let powerFailures = 0;
        let powerTimer = null;
        // Compare what a visitor perceives (state, tone, text), not raw
        // markup: browsers re-serialise SVG, so an innerHTML comparison
        // would rewrite the live region - and re-announce it to screen
        // readers - on every poll even when nothing changed.
        const powerKey = (tone, state, text) => tone + '|' + state + '|' + text.replace(/\s+/g, ' ').trim();
        let lastPowerKey = powerKey(
            (powerStatus.className.match(/power-tone-(\w+)/) || [])[1] || '',
            powerStatus.dataset.powerState || '', powerStatus.textContent);
        const setPower = (tone, state, html) => {
            const probe = document.createElement('span');
            probe.innerHTML = html;
            const key = powerKey(tone, state, probe.textContent);
            if (key === lastPowerKey) return;
            lastPowerKey = key;
            const stateChanged = powerStatus.dataset.powerState !== state;
            powerStatus.className = 'power-status power-tone-' + tone;
            powerStatus.dataset.powerState = state;
            powerStatus.innerHTML = html;
            // Announce state changes only (e.g. "Running on battery"),
            // never the estimate drifting by a percent.
            if (stateChanged && powerAnnounce) {
                powerAnnounce.textContent = probe.textContent.replace(/\s+/g, ' ').replace(/~\d+%/, '').trim();
            }
        };
        const refreshPower = async () => {
            try {
                const res = await fetch('/?fetch=power', { cache: 'no-store' });
                if (!res.ok) throw new Error('HTTP ' + res.status);
                const data = await res.json();
                if (typeof data.html !== 'string' || typeof data.tone !== 'string') throw new Error('bad payload');
                powerFailures = 0;
                setPower(data.tone, data.state || '', data.html);
                // Battery panel: replace only while closed or when it
                // changed, so an open panel does not lose keyboard focus.
                const panel = document.getElementById('power-panel');
                if (panel && typeof data.panel === 'string' && panel.outerHTML !== data.panel) {
                    const focusInside = panel.contains(document.activeElement);
                    if (!focusInside) panel.outerHTML = data.panel;
                }
            } catch (e) {
                powerFailures++;
                if (powerFailures >= 2) {
                    // No icon: the old battery-fill drawing would be stale too.
                    setPower('muted', 'unreachable',
                        '<span class="power-status-text"><span class="power-status-primary">Power status unavailable</span>' +
                        ' <span aria-hidden="true">&middot;</span> Not updating</span>');
                    // Never leave old battery values on show in the panel.
                    const panel = document.getElementById('power-panel');
                    if (panel && !panel.dataset.unreachable) {
                        panel.dataset.unreachable = '1';
                        panel.innerHTML = '<p class="power-panel-title">Battery</p>' +
                            '<p class="power-panel-warn power-panel-warn-muted">PirateBox is not answering, so no battery values are shown.</p>' +
                            '<p class="home-clock-more"><a href="/utility/status/">All system stats &rarr;</a></p>';
                    }
                }
            }
        };
        const startPower = () => {
            if (powerTimer === null) powerTimer = setInterval(refreshPower, POWER_POLL_MS);
        };
        const stopPower = () => {
            if (powerTimer !== null) { clearInterval(powerTimer); powerTimer = null; }
        };
        document.addEventListener('visibilitychange', () => {
            if (document.hidden) { stopPower(); } else { refreshPower(); startPower(); }
        });
        if (!document.hidden) startPower();

        // Battery panel open/close: Escape returns focus, a tap outside
        // closes it, opening refreshes it at once (same as the clock).
        const powerDetails = document.getElementById('power-details');
        if (powerDetails) {
            powerDetails.addEventListener('toggle', () => { if (powerDetails.open) refreshPower(); });
            powerDetails.addEventListener('keydown', (ev) => {
                if (ev.key === 'Escape' && powerDetails.open) {
                    powerDetails.open = false;
                    powerDetails.querySelector('summary').focus();
                }
            });
            document.addEventListener('click', (ev) => {
                if (powerDetails.open && !powerDetails.contains(ev.target)) powerDetails.open = false;
            });
        }
    }

    // Radio Reference search/filter (utility/radio/index.php) - progressive
    // enhancement: every entry is already server-rendered and reachable via
    // native <details>/<summary> expansion with JS entirely off. This just
    // adds live text search + category chip filtering on top, matching the
    // existing fileSearch technique above (filter already-rendered elements
    // client-side - no extra request, no server round-trip).
    const radioSearch = document.getElementById('radioSearch');
    const radioChips = document.getElementById('radioChips');
    if (radioSearch && radioChips) {
        const entries = Array.from(document.querySelectorAll('.radio-entry'));
        const sections = Array.from(document.querySelectorAll('[data-group-section]'));
        const noResults = document.getElementById('radioNoResults');
        let activeGroup = 'all';

        function applyRadioFilter() {
            const query = radioSearch.value.trim().toLowerCase();
            let anyVisible = false;

            entries.forEach(entry => {
                const groupMatch = activeGroup === 'all' || entry.dataset.group === activeGroup;
                const textMatch = query === '' || (entry.dataset.search || '').includes(query);
                const visible = groupMatch && textMatch;
                entry.hidden = !visible;
                if (visible) anyVisible = true;
            });

            sections.forEach(section => {
                const hasVisible = section.querySelector('.radio-entry:not([hidden])') !== null;
                section.hidden = !hasVisible;
            });

            if (noResults) noResults.hidden = anyVisible;
        }

        radioSearch.addEventListener('input', applyRadioFilter);

        radioChips.querySelectorAll('.radio-chip').forEach(chip => {
            chip.addEventListener('click', () => {
                radioChips.querySelectorAll('.radio-chip').forEach(c => c.classList.remove('active'));
                chip.classList.add('active');
                activeGroup = chip.dataset.group;
                applyRadioFilter();
            });
        });
    }

    // Deep-link support (Stage 8, Global Search): if the page was opened
    // with a URL fragment matching a reference entry's id (e.g.
    // /utility/radio/#noaa-weather-radio, as search results now link to),
    // open that entry and scroll to it. Works on every page that uses the
    // shared .radio-entry <details> component - no per-page wiring needed.
    // A no-op on any page without a matching id, and does nothing at all
    // if there's no fragment - plain in-page anchors still work normally.
    // Also on hashchange, so in-page links (the Emergency page's situation
    // tiles) open their topic too; a filter that hid it is cleared first.
    function openHashedEntry() {
        if (!window.location.hash) return;
        const target = document.getElementById(decodeURIComponent(window.location.hash.slice(1)));
        if (!target || !target.classList.contains('radio-entry')) return;
        if (target.hidden && radioSearch && radioChips) {
            radioSearch.value = '';
            const all = radioChips.querySelector('[data-group="all"]');
            if (all) all.click();
        }
        target.open = true;
        target.scrollIntoView({ block: 'start' });
    }
    openHashedEntry();
    window.addEventListener('hashchange', openHashedEntry);
});
// Map Library viewer (2026-12-04, public/utility/maps/library/view.php).
// Zoom/pan for one large map image: wheel or pinch to zoom about the
// pointer, drag to pan, double-click/double-tap to zoom in, keyboard
// (+ - 0 1 F and arrows), buttons, full screen. CSS transforms only, no
// library. Without this script the image just shows at page width.
document.addEventListener('DOMContentLoaded', function () {
    const box = document.getElementById('maplib-viewer');
    if (!box) return;
    const img = box.querySelector('img');
    const controls = box.querySelector('.maplib-controls');
    const hint = box.querySelector('.maplib-zoom-hint');
    const W = parseInt(box.getAttribute('data-width'), 10) || img.naturalWidth;
    const H = parseInt(box.getAttribute('data-height'), 10) || img.naturalHeight;
    if (!W || !H) return;
    box.classList.add('maplib-viewer-js');
    if (controls) controls.hidden = false;
    if (hint) hint.hidden = false;
    img.style.width = W + 'px';
    img.style.height = H + 'px';

    let scale = 1, tx = 0, ty = 0, fit = 1;
    const maxScale = function () { return Math.max(4, fit * 2); };
    const apply = function () {
        img.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + scale + ')';
    };
    const clamp = function () {
        const cw = box.clientWidth, ch = box.clientHeight;
        const sw = W * scale, sh = H * scale;
        // Keep the map on screen: centre it when smaller than the box.
        tx = sw <= cw ? (cw - sw) / 2 : Math.min(0, Math.max(cw - sw, tx));
        ty = sh <= ch ? (ch - sh) / 2 : Math.min(0, Math.max(ch - sh, ty));
    };
    const zoomAt = function (factor, cx, cy) {
        const ns = Math.min(maxScale(), Math.max(fit, scale * factor));
        const k = ns / scale;
        tx = cx - (cx - tx) * k;
        ty = cy - (cy - ty) * k;
        scale = ns;
        clamp();
        apply();
    };
    const doFit = function () {
        fit = Math.min(box.clientWidth / W, box.clientHeight / H, 1);
        scale = fit;
        clamp();
        apply();
    };
    const centre = function () { return [box.clientWidth / 2, box.clientHeight / 2]; };
    const local = function (ev) {
        const r = box.getBoundingClientRect();
        return [ev.clientX - r.left, ev.clientY - r.top];
    };

    box.addEventListener('wheel', function (ev) {
        ev.preventDefault();
        const p = local(ev);
        zoomAt(Math.exp(-ev.deltaY * (ev.deltaMode === 1 ? 0.05 : 0.0015)), p[0], p[1]);
    }, { passive: false });

    const pts = new Map();
    let pinchDist = 0, lastTap = 0, moved = false;
    box.addEventListener('pointerdown', function (ev) {
        if (ev.target.closest('.maplib-controls')) return;
        box.setPointerCapture(ev.pointerId);
        pts.set(ev.pointerId, local(ev));
        moved = false;
        if (pts.size === 2) {
            const a = Array.from(pts.values());
            pinchDist = Math.hypot(a[0][0] - a[1][0], a[0][1] - a[1][1]);
        }
        box.classList.add('dragging');
    });
    box.addEventListener('pointermove', function (ev) {
        if (!pts.has(ev.pointerId)) return;
        const p = local(ev);
        const old = pts.get(ev.pointerId);
        pts.set(ev.pointerId, p);
        if (pts.size === 1) {
            if (Math.abs(p[0] - old[0]) + Math.abs(p[1] - old[1]) > 1) moved = true;
            tx += p[0] - old[0];
            ty += p[1] - old[1];
            clamp();
            apply();
        } else if (pts.size === 2) {
            moved = true;
            const a = Array.from(pts.values());
            const d = Math.hypot(a[0][0] - a[1][0], a[0][1] - a[1][1]);
            if (pinchDist > 0) zoomAt(d / pinchDist, (a[0][0] + a[1][0]) / 2, (a[0][1] + a[1][1]) / 2);
            pinchDist = d;
        }
    });
    const up = function (ev) {
        if (!pts.has(ev.pointerId)) return;
        const p = pts.get(ev.pointerId);
        pts.delete(ev.pointerId);
        if (pts.size < 2) pinchDist = 0;
        if (!pts.size) box.classList.remove('dragging');
        if (ev.type === 'pointerup' && !moved) {
            const now = Date.now();
            if (now - lastTap < 350) {
                zoomAt(2, p[0], p[1]);
                lastTap = 0;
            } else {
                lastTap = now;
            }
        }
    };
    box.addEventListener('pointerup', up);
    box.addEventListener('pointercancel', up);

    const act = function (what) {
        const c = centre();
        if (what === 'in') zoomAt(1.5, c[0], c[1]);
        else if (what === 'out') zoomAt(1 / 1.5, c[0], c[1]);
        else if (what === 'fit') doFit();
        else if (what === 'actual') zoomAt(1 / scale, c[0], c[1]);
        else if (what === 'full') {
            if (document.fullscreenElement) document.exitFullscreen();
            else if (box.requestFullscreen) box.requestFullscreen().catch(function () {});
        }
    };
    if (controls) {
        controls.addEventListener('click', function (ev) {
            const b = ev.target.closest('button[data-zoom]');
            if (b) act(b.getAttribute('data-zoom'));
        });
    }
    box.addEventListener('keydown', function (ev) {
        const map = { '+': 'in', '=': 'in', '-': 'out', '_': 'out', '0': 'fit', '1': 'actual', 'f': 'full', 'F': 'full' };
        const step = 80;
        if (map[ev.key]) { act(map[ev.key]); ev.preventDefault(); return; }
        const pan = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[ev.key];
        if (pan) {
            tx += pan[0]; ty += pan[1];
            clamp(); apply();
            ev.preventDefault();
        }
    });
    let resizeTimer = null;
    const refit = function () {
        const wasFit = Math.abs(scale - fit) < 1e-6;
        fit = Math.min(box.clientWidth / W, box.clientHeight / H, 1);
        if (wasFit || scale < fit) scale = fit;
        clamp();
        apply();
    };
    window.addEventListener('resize', function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(refit, 100); });
    document.addEventListener('fullscreenchange', function () { setTimeout(doFit, 50); });
    doFit();
});

// Confirmation for destructive admin actions (2026-12-06): any submit button
// or form with data-confirm asks first. Without JavaScript the action simply
// runs, as before.
document.addEventListener('submit', function (ev) {
    const b = ev.submitter;
    const msg = (b && b.dataset && b.dataset.confirm) || (ev.target.dataset && ev.target.dataset.confirm);
    if (msg && !window.confirm(msg)) ev.preventDefault();
});
// Local Information editor: add/remove telephone rows. The server renders
// existing numbers plus a blank row, so the form works without this.
document.addEventListener('DOMContentLoaded', function () {
    const box = document.querySelector('.li-phone-rows');
    const addBtn = document.querySelector('.li-phone-add');
    if (!box || !addBtn) return;
    function wire(row) {
        const rm = row.querySelector('.li-phone-remove');
        rm.hidden = false;
        rm.addEventListener('click', function () {
            if (box.children.length > 1) row.remove();
            else row.querySelectorAll('input').forEach(function (i) { i.value = ''; });
        });
    }
    Array.prototype.forEach.call(box.children, wire);
    addBtn.hidden = false;
    addBtn.addEventListener('click', function () {
        if (box.children.length >= 12) return;
        const row = box.lastElementChild.cloneNode(true);
        row.querySelectorAll('input').forEach(function (i) { i.value = ''; });
        row.querySelector('select').value = 'info';
        box.appendChild(row);
        wire(row);
        row.querySelector('input').focus();
    });
});
