// Web App playback is always enabled; website playback is optional.
function isPlaybackEnabled() {
    return isStandaloneApp() || window.BOX4ONE_CONFIG?.ENABLE_WEBSITE_PLAY === true;
}

const JOB_CODE_REGEX =
    /^[a-z0-9]{10}$/;


const homeView =
    document.getElementById(
        "homeView"
    );

const jobView =
    document.getElementById(
        "jobView"
    );

const queueView =
    document.getElementById(
        "queueView"
    );


const homeForm =
    document.getElementById(
        "homeForm"
    );

const mainInput =
    document.getElementById(
        "mainInput"
    );

const inputShell =
    document.querySelector(
        ".input-shell"
    );

const formatPanel =
    document.getElementById(
        "formatPanel"
    );

const formatButtons =
    document.querySelectorAll(
        ".format-button"
    );


const jobCodeElement =
    document.getElementById(
        "jobCode"
    );

const statusBadge =
    document.getElementById(
        "statusBadge"
    );

const statusTitle =
    document.getElementById(
        "statusTitle"
    );

const statusText =
    document.getElementById(
        "statusText"
    );

const progressNumbers =
    document.getElementById(
        "progressNumbers"
    );

const progressBarWrap =
    document.getElementById(
        "progressBarWrap"
    );

const progressBar =
    document.getElementById(
        "progressBar"
    );

const expirationBox =
    document.getElementById(
        "expirationBox"
    );

const expirationText =
    document.getElementById(
        "expirationText"
    );

const filesSection =
    document.getElementById(
        "filesSection"
    );

const filesCount =
    document.getElementById(
        "filesCount"
    );

const filesList =
    document.getElementById(
        "filesList"
    );

const downloadAllButton =
    document.getElementById(
        "downloadAllButton"
    );

const jobErrorBox =
    document.getElementById(
        "jobErrorBox"
    );

const jobErrorText =
    document.getElementById(
        "jobErrorText"
    );


const queueActive =
    document.getElementById(
        "queueActive"
    );

const queueWaiting =
    document.getElementById(
        "queueWaiting"
    );

const queueTotal =
    document.getElementById(
        "queueTotal"
    );

const queueList =
    document.getElementById(
        "queueList"
    );

const queuePagination =
    document.getElementById(
        "queuePagination"
    );

const queuePrevious =
    document.getElementById(
        "queuePrevious"
    );

const queueNext =
    document.getElementById(
        "queueNext"
    );

const queuePageText =
    document.getElementById(
        "queuePageText"
    );


const homeError =
    document.getElementById(
        "homeError"
    );


let downloadAccessWord =
    sessionStorage.getItem(
        "box4one-download-access"
    );

let unlocked = Boolean(downloadAccessWord);
let accessMode = sessionStorage.getItem("box4one-access-mode");


let queueAccessWord =
    sessionStorage.getItem(
        "box4one-queue-access"
    );


let pendingUrl =
    null;

let pollTimer =
    null;

let expirationTimer =
    null;

let queueTimer =
    null;

let currentJob =
    null;

let currentQueuePage =
    1;


let pollFailureCount =
    0;


let queueFailureCount =
    0;


// Monotonic queue request id: only the latest request may render.
let queueRequestId =
    0;


/* ===================================================== */
/* ENVIRONMENT */
/* ===================================================== */

function isStandaloneApp() {

    const iosStandalone =
        window.navigator
            .standalone
        === true;


    const displayStandalone =
        window.matchMedia(
            "(display-mode: standalone)"
        ).matches;


    return (
        iosStandalone
        ||
        displayStandalone
    );
}


function isIOSWebApp() {
    const ios = window.navigator.standalone === true
        || /iPhone|iPad|iPod/.test(window.navigator.userAgent || "")
        || (window.navigator.platform === "MacIntel" && window.navigator.maxTouchPoints > 1);
    return ios && isStandaloneApp();
}

/*
 * Returns false (instead of throwing) when the link cannot be made
 * safe: callers keep the file row rendered but leave the control inert.
 */
function prepareDownloadLink(link) {
    link.removeAttribute("target");
    link.removeAttribute("rel");
    if (isIOSWebApp()) {
        let url = null;
        try {
            url = new URL(link.href, window.location.origin);
        } catch {
            return false;
        }
        if (url.origin !== window.location.origin || url.protocol !== "https:") {
            return false;
        }
        // Only replace the leading protocol; preserve filenames/query parameters.
        link.href = "x-safari-https:" + url.href.slice("https:".length);
        link.removeAttribute("download");
    } else if (isStandaloneApp()) {
        link.setAttribute("download", "");
    }
    return true;
}


/* ===================================================== */
/* ROUTING */
/* ===================================================== */

function getJobCodeFromPath() {

    const path =
        window.location.pathname;


    let match =
        path.match(
            /^\/([a-z0-9]{10})\/?$/
        );


    if (match) {

        return match[1];
    }


    match =
        path.match(
            /^\/job\/([a-z0-9]{10})\/?$/
        );


    if (match) {

        return match[1];
    }


    return null;
}


function isQueuePath() {

    return (
        window.location.pathname
        === "/queue"

        ||

        window.location.pathname
        === "/queue/"
    );
}


function openJob(
    jobCode
) {

    window.location.href =
        `/${jobCode.toLowerCase()}`;
}


/* ===================================================== */
/* API */
/* ===================================================== */

const API_REQUEST_TIMEOUT_MS =
    15000;


async function apiRequest(
    url,
    options = {}
) {

    /*
     * Abort stalled requests so polling can never hang forever.
     * A manual AbortController keeps Safari compatibility;
     * AbortSignal.timeout() is unavailable there.
     */

    const controller =
        new AbortController();


    const timeoutId =
        window.setTimeout(
            () => controller.abort(),
            API_REQUEST_TIMEOUT_MS
        );


    try {

        const response =
            await fetch(
                url,
                {
                    ...options,
                    headers: {
                        ...options.headers,
                        ...(isStandaloneApp() ? {"X-Web-App": "1"} : {})
                    },
                    signal:
                        controller.signal
                }
            );


        let data =
            null;


        try {

            data =
                await response.json();

        } catch {

            data =
                null;
        }


        if (!response.ok) {

            let message =
                `Request failed (${response.status})`;


            if (
                data
                && typeof data.detail
                    === "string"
            ) {

                message =
                    data.detail;
            }


            const error =
                new Error(
                    message
                );


            error.status =
                response.status;


            throw error;
        }


        return data;

    } catch (
        error
    ) {

        /*
         * Pass processed API errors through untouched;
         * convert an abort into a recognizable timeout error.
         */

        if (
            error
            && error.status
        ) {

            throw error;
        }


        if (
            error
            && error.name
                === "AbortError"
        ) {

            const timeoutError =
                new Error(
                    "Request timed out"
                );


            timeoutError.timeout =
                true;


            throw timeoutError;
        }


        throw error;

    } finally {

        window.clearTimeout(
            timeoutId
        );
    }
}


// Establish a browser identity before submitting a job.
// The promise is cached only while pending or fulfilled: a rejected
// request is discarded so the next submission can retry it.
let browserIdentityPromise =
    null;


function ensureBrowserIdentity() {

    if (
        !browserIdentityPromise
    ) {

        browserIdentityPromise =
            apiRequest(
                "/api/limits"
            );


        browserIdentityPromise
            .catch(
                () => {
                    // Drop the rejected promise; retry on the next submit.
                    browserIdentityPromise =
                        null;
                }
            );
    }


    return browserIdentityPromise;
}


ensureBrowserIdentity();


/* ===================================================== */
/* ACCESS */
/* ===================================================== */

async function checkAccessWord(
    word
) {

    try {

        return await apiRequest(
            "/api/access",
            {
                method:
                    "POST",

                headers: {
                    "Content-Type":
                        "application/json"
                },

                body:
                    JSON.stringify(
                        {
                            word:
                                word
                        }
                    )
            }
        );

    } catch {

        return null;
    }
}


function enableDownloadMode(word) {

    downloadAccessWord = isStandaloneApp() ? null : word;
    accessMode = "download";
    sessionStorage.setItem("box4one-access-mode", accessMode);

    unlocked =
        true;


    sessionStorage.setItem(
        "box4one-download-access",
        isStandaloneApp() ? "" : word
    );


    inputShell.classList.add(
        "unlocked"
    );


    mainInput.value =
        "";


    document.getElementById("homeQueueLink").classList.add("hidden");
    mainInput.focus();
}


function enableQueueMode(
    word
) {

    accessMode = "queue";
    unlocked = true;
    queueAccessWord = isStandaloneApp() ? null : word;
    downloadAccessWord = isStandaloneApp() ? null : word;
    sessionStorage.setItem("box4one-access-mode", "queue");
    sessionStorage.setItem("box4one-download-access", downloadAccessWord || "");


    sessionStorage.setItem(
        "box4one-queue-access",
        queueAccessWord || ""
    );


    window.location.href =
        "/queue";
}


/* ===================================================== */
/* HOME */
/* ===================================================== */

function hideFormatPanel() {

    formatPanel.classList.remove(
        "visible"
    );


    pendingUrl =
        null;
}


function updateFormatPanelViewport() {
    const viewport = window.visualViewport;
    const inset = viewport
        ? Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop)
        : 0;
    formatPanel.style.setProperty("--keyboard-inset", `${inset}px`);
}

if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", updateFormatPanelViewport);
    window.visualViewport.addEventListener("scroll", updateFormatPanelViewport);
}
window.addEventListener("resize", updateFormatPanelViewport);

function showFormatPanel(url) {
    hideHomeError();
    pendingUrl = url;
    // Input is complete; dismiss the keyboard before choosing a format.
    mainInput.blur();
    updateFormatPanelViewport();
    formatPanel.classList.add("visible");
}


function showHomeError(
    message
) {

    homeError.textContent =
        message;


    homeError.classList.remove(
        "hidden"
    );
}


function hideHomeError() {

    homeError.classList.add(
        "hidden"
    );
}


/*
 * Prefer the backend detail string when the API provided one;
 * fall back to a safe, generic explanation otherwise.
 */
function describeSubmissionError(
    error
) {

    const status =
        error
            ? Number(
                error.status
            )
            : 0;


    const hasDetail =
        Number.isInteger(
            status
        )

        && status > 0

        && typeof error.message
            === "string"

        && error.message
            !== `Request failed (${status})`;


    if (
        status === 403
    ) {

        return (
            "Доступ сброшен. "
            + "Введите код доступа заново."
        );
    }


    if (
        hasDetail
    ) {

        return error.message;
    }


    if (
        status === 429
    ) {

        return (
            "Достигнут лимит активных заданий. "
            + "Дождитесь завершения текущего."
        );
    }


    if (
        status === 422
        || status === 400
    ) {

        return (
            "Недопустимая ссылка. "
            + "Проверьте адрес и попробуйте ещё раз."
        );
    }


    if (
        status >= 500
    ) {

        return (
            "Сервер временно недоступен. "
            + "Повторите попытку позже."
        );
    }


    if (
        status > 0
    ) {

        return (
            "Не удалось создать задание. "
            + "Попробуйте ещё раз."
        );
    }


    return (
        "Нет соединения с сервером. "
        + "Проверьте сеть и попробуйте ещё раз."
    );
}


function isJobCode(
    value
) {

    return JOB_CODE_REGEX.test(
        value.toLowerCase()
    );
}


function isValidUrl(
    value
) {

    try {

        const url =
            new URL(
                value
            );


        return (
            url.protocol
                === "http:"

            ||

            url.protocol
                === "https:"
        );

    } catch {

        return false;
    }
}


mainInput.addEventListener(
    "input",
    () => {

        hideFormatPanel();

        hideHomeError();
    }
);


homeForm.addEventListener(
    "submit",
    async (
        event
    ) => {

        event.preventDefault();


        const value =
            mainInput
                .value
                .trim();


        if (!value) {
            return;
        }


        /*
         * ACCESS WORDS ARE ALWAYS CHECKED FIRST.
         *
         * This is intentionally independent of the current
         * unlocked state.
         *
         * - downloader access word:
         *     unlocks creation of new jobs
         *
         * - queue/admin access word:
         *     always opens /queue
         *
         * This check must remain before JOB_CODE_REGEX because
         * an access word may itself look like a 10-character
         * job code.
         */

        const access =
            await checkAccessWord(
                value
            );


        if (
            access
            && access.mode
                === "queue"
        ) {

            enableQueueMode(
                value
            );

            return;
        }


        if (
            access
            && access.mode
                === "download"
        ) {

            enableDownloadMode(value);

            return;
        }


        /*
         * EXISTING JOB CODES ARE ALWAYS AVAILABLE.
         *
         * Looking up an existing/active/completed job does not
         * require downloader unlock.
         */

        if (
            isJobCode(
                value
            )
        ) {

            openJob(
                value
            );

            return;
        }


        /*
         * Only creation of a NEW job from a URL requires
         * downloader access.
         */

        if (!unlocked) {

            return;
        }


        if (
            isValidUrl(
                value
            )
        ) {

            showFormatPanel(
                value
            );

            return;
        }
    }
);


formatButtons.forEach(
    (
        button
    ) => {

        button.addEventListener(
            "click",
            async () => {

                if (!pendingUrl) {

                    return;
                }


                const media =
                    button.dataset.media;


                const quality =
                    button.dataset.quality;


                const url =
                    pendingUrl;


                formatButtons.forEach(
                    (
                        item
                    ) => {

                        item.disabled =
                            true;
                    }
                );


                try {
                    await ensureBrowserIdentity();

                    const result =
                        await apiRequest(
                            "/api/jobs",
                            {
                                method:
                                    "POST",

                                headers: {
                                    "Content-Type":
                                        "application/json",
                                    "X-Download-Access":
                                        downloadAccessWord || ""
                                },

                                body:
                                    JSON.stringify(
                                        {
                                            source_url:
                                                url,

                                            media_type:
                                                media,

                                            quality:
                                                quality
                                        }
                                    )
                            }
                        );


                    if (
                        typeof result.job_code
                            === "string"

                        &&

                        isJobCode(
                            result.job_code
                        )
                    ) {

                        openJob(
                            result.job_code
                        );


                        return;
                    }


                    showHomeError(
                        "Сервер вернул некорректный код задания. "
                        + "Попробуйте ещё раз."
                    );

                } catch (error) {

                    if (error.status === 403) {
                        sessionStorage.removeItem("box4one-download-access");
                        downloadAccessWord = null;
                        unlocked = false;
                        accessMode = null;
                        sessionStorage.removeItem("box4one-access-mode");
                        inputShell.classList.remove("unlocked");
                        hideFormatPanel();
                        mainInput.value = "";
                        mainInput.focus();
                    }


                    showHomeError(
                        describeSubmissionError(
                            error
                        )
                    );

                }


                formatButtons.forEach(
                    (
                        item
                    ) => {

                        item.disabled =
                            false;
                    }
                );
            }
        );
    }
);


document.addEventListener(
    "keydown",
    (
        event
    ) => {

        if (
            event.key
            === "Escape"
        ) {

            hideFormatPanel();
        }
    }
);


/* ===================================================== */
/* HELPERS */
/* ===================================================== */

function formatBytes(
    bytes
) {

    if (
        !Number.isFinite(
            bytes
        )

        ||

        bytes < 0
    ) {

        return "—";
    }


    const units = [
        "B",
        "KB",
        "MB",
        "GB"
    ];


    let value =
        bytes;


    let index =
        0;


    while (
        value >= 1024
        && index
            < units.length - 1
    ) {

        value /=
            1024;


        index +=
            1;
    }


    const digits =
        index === 0
            ? 0
            : value >= 100
                ? 0
                : value >= 10
                    ? 1
                    : 2;


    return (
        value.toFixed(
            digits
        )
        + " "
        + units[index]
    );
}


function parseUtcDate(
    value
) {

    if (!value) {

        return null;
    }


    let normalized =
        value;


    if (
        !normalized.endsWith(
            "Z"
        )

        &&

        !/[+-]\d\d:\d\d$/.test(
            normalized
        )
    ) {

        normalized +=
            "Z";
    }


    const date =
        new Date(
            normalized
        );


    if (
        Number.isNaN(
            date.getTime()
        )
    ) {

        return null;
    }


    return date;
}


function isExpiredDate(
    value
) {

    const date =
        parseUtcDate(
            value
        );


    if (!date) {

        return false;
    }


    return (
        date.getTime()
        <= Date.now()
    );
}


function formatRemaining(
    value
) {

    const date =
        parseUtcDate(
            value
        );


    if (!date) {

        return "—";
    }


    const seconds =
        Math.max(
            0,

            Math.floor(
                (
                    date.getTime()
                    - Date.now()
                )
                / 1000
            )
        );


    if (
        seconds <= 0
    ) {

        return "expired";
    }


    const hours =
        Math.floor(
            seconds
            / 3600
        );


    const minutes =
        Math.floor(
            (
                seconds
                % 3600
            )
            / 60
        );


    const secs =
        seconds
        % 60;


    if (
        hours > 0
    ) {

        return (
            `${hours}h ${minutes}m`
        );
    }


    if (
        minutes > 0
    ) {

        return (
            `${minutes}m ${secs}s`
        );
    }


    return (
        `${secs}s`
    );
}


function formatCreatedAt(
    value
) {

    const date =
        parseUtcDate(
            value
        );


    if (!date) {

        return "—";
    }


    return date.toLocaleString(
        undefined,
        {
            year:
                "numeric",

            month:
                "2-digit",

            day:
                "2-digit",

            hour:
                "2-digit",

            minute:
                "2-digit"
        }
    );
}


/* ===================================================== */
/* FILES */
/* ===================================================== */

function clearFiles() {

    filesSection.classList.add(
        "hidden"
    );


    filesList.innerHTML =
        "";


    filesCount.textContent =
        "0";


    downloadAllButton.classList.add(
        "hidden"
    );


    downloadAllButton.classList.remove(
        "busy"
    );


    downloadAllButton.classList.remove(
        "unavailable"
    );


    downloadAllButton.removeAttribute(
        "aria-disabled"
    );


    downloadAllButton.textContent =
        "Download all";


    downloadAllButton.removeAttribute(
        "href"
    );


    downloadAllButton.removeAttribute(
        "target"
    );


    downloadAllButton.removeAttribute(
        "rel"
    );
}


/*
 * Marks a download control inert when its URL cannot be verified or
 * made safe; the file row stays visible and readable.
 */
function markDownloadUnavailable(
    control
) {

    control.removeAttribute(
        "href"
    );


    control.classList.add(
        "unavailable"
    );


    control.setAttribute(
        "aria-disabled",
        "true"
    );
}


function renderFiles(
    files,
    jobCode
) {

    filesList.innerHTML =
        "";


    filesCount.textContent =
        files.length;


    /*
     * Only a validated job code may appear in a download URL.
     */

    const safeJobCode =
        isJobCode(
            jobCode
        )
            ? jobCode.toLowerCase()
            : null;


    let unavailableCount =
        0;


    if (
        files.length > 1
        && safeJobCode
    ) {

        downloadAllButton.href =
            `/api/jobs/${safeJobCode}/archive`;


        if (
            prepareDownloadLink(
                downloadAllButton
            )
        ) {

            downloadAllButton.classList.remove(
                "hidden"
            );

        } else {

            markDownloadUnavailable(
                downloadAllButton
            );


            unavailableCount +=
                1;


            downloadAllButton.classList.remove(
                "hidden"
            );
        }

    } else {

        downloadAllButton.classList.add(
            "hidden"
        );
    }


    files.forEach(
        (
            file
        ) => {

            const row =
                document.createElement(
                    "div"
                );


            row.className =
                "file-item";


            const name =
                document.createElement(
                    "div"
                );


            name.className =
                "file-name";


            name.textContent =
                file.filename;


            name.title =
                file.filename;


            const size =
                document.createElement(
                    "div"
                );


            size.className =
                "file-size";


            size.textContent =
                formatBytes(
                    file.size_bytes
                );


            const actions = document.createElement("div");
            actions.className = "file-actions";
            if (isPlaybackEnabled() && /\.(mp4|mp3)$/i.test(file.filename)) {
                const play = document.createElement("button");
                play.type = "button";
                play.className = "home-button file-icon-button";
                play.title = "Play";
                play.setAttribute("aria-label", `Play ${file.filename}`);
                play.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
                play.addEventListener("click", () => playInsideApp(file));
                actions.appendChild(play);
            }
            const link = document.createElement("a");
            link.className = "home-button file-icon-button";
            const expectedPrefix =
                safeJobCode
                    ? `/api/jobs/${safeJobCode}/files/`
                    : null;
            const isSafeFileUrl =
                typeof file.download_url === "string"
                && expectedPrefix !== null
                && file.download_url.startsWith(expectedPrefix);
            if (isSafeFileUrl) {
                link.href = file.download_url;
                if (prepareDownloadLink(link)) {
                    link.addEventListener("click", () => {
                        if (isStandaloneApp()) showDownloadNotice();
                    });
                } else {
                    markDownloadUnavailable(link);
                    unavailableCount += 1;
                }
            } else {
                markDownloadUnavailable(link);
                unavailableCount += 1;
            }
            link.title = isSafeFileUrl ? "Download" : "Download unavailable";
            link.setAttribute("aria-label", `Download ${file.filename}`);
            link.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M5 17v4h14v-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
            actions.appendChild(link);
            row.append(name, size, actions);

            filesList.appendChild(
                row
            );
        }
    );


    if (
        unavailableCount > 0
    ) {

        showNotice(
            "Скачивание недоступно",
            "Ссылка на скачивание настроена некорректно. "
            + "Откройте BOX4ONE в обычном браузере и скачайте файл оттуда.",
            false
        );
    }
}


downloadAllButton.addEventListener(
    "click",
    (
        event
    ) => {

        if (
            downloadAllButton
                .classList
                .contains(
                    "unavailable"
                )
        ) {

            event.preventDefault();

            return;
        }


        if (
            downloadAllButton
                .classList
                .contains(
                    "busy"
                )
        ) {

            event.preventDefault();

            return;
        }


        if (isStandaloneApp()) showDownloadNotice();
        downloadAllButton.classList.add(
            "busy"
        );


        downloadAllButton.textContent =
            "Starting…";


        window.setTimeout(
            () => {

                downloadAllButton.classList.remove(
                    "busy"
                );


                downloadAllButton.textContent =
                    "Download all";

            },
            5000
        );
    }
);


/* ===================================================== */
/* JOB */
/* ===================================================== */

function setStatus(
    badge,
    title,
    text
) {

    statusBadge.textContent =
        badge;


    statusTitle.textContent =
        title;


    statusText.textContent =
        text;
}


function renderExpired() {

    if (!currentJob) {

        return;
    }


    currentJob = {
        ...currentJob,

        status:
            "expired",

        files:
            [],
    };


    clearPoll();

    clearFiles();


    progressNumbers.classList.add(
        "hidden"
    );


    progressBarWrap.classList.add(
        "hidden"
    );


    expirationBox.classList.add(
        "hidden"
    );


    jobErrorBox.classList.add(
        "hidden"
    );


    setStatus(
        "Expired",
        "Expired",
        "Files are no longer available."
    );


    if (
        expirationTimer
        !== null
    ) {

        window.clearInterval(
            expirationTimer
        );


        expirationTimer =
            null;
    }
}


function updateExpiration() {

    if (
        !currentJob

        ||

        currentJob.status
            !== "completed"

        ||

        !currentJob.expires_at
    ) {

        expirationBox.classList.add(
            "hidden"
        );

        return;
    }


    if (
        isExpiredDate(
            currentJob.expires_at
        )
    ) {

        renderExpired();

        return;
    }


    expirationBox.classList.remove(
        "hidden"
    );


    expirationText.textContent =
        formatRemaining(
            currentJob.expires_at
        );
}


function renderJob(
    job
) {

    if (
        job.status
            === "completed"

        &&

        job.expires_at

        &&

        isExpiredDate(
            job.expires_at
        )
    ) {

        job = {
            ...job,

            status:
                "expired",

            files:
                [],
        };
    }


    currentJob =
        job;


    jobCodeElement.textContent =
        job.job_code;


    progressNumbers.classList.add(
        "hidden"
    );


    progressBarWrap.classList.add(
        "hidden"
    );


    clearFiles();


    expirationBox.classList.add(
        "hidden"
    );


    jobErrorBox.classList.add(
        "hidden"
    );


    switch (
        job.status
    ) {

        case "queued":

            setStatus(
                "Queued",
                "Waiting",
                "The job will start automatically."
            );

            break;


        case "downloading":
        case "processing": {

            setStatus(
                job.status,

                job.status
                    === "processing"
                    ? "Processing"
                    : "Downloading",

                ""
            );


            const total =
                Number(
                    job.total_items
                );


            const completed =
                Number(
                    job.completed_items
                );


            if (
                Number.isFinite(
                    total
                )

                &&

                total > 0
            ) {

                progressNumbers.classList.remove(
                    "hidden"
                );


                progressBarWrap.classList.remove(
                    "hidden"
                );


                progressNumbers.textContent =
                    `${completed} / ${total}`;


                const percentage =
                    Math.min(
                        100,

                        Math.max(
                            0,

                            completed
                            / total
                            * 100
                        )
                    );


                progressBar.style.width =
                    `${percentage}%`;
            }


            break;
        }


        case "completed":

            setStatus(
                "Completed",
                "Ready",
                ""
            );


            progressNumbers.classList.remove(
                "hidden"
            );


            progressBarWrap.classList.remove(
                "hidden"
            );


            progressNumbers.textContent =
                `${job.completed_items} / ${job.total_items}`;


            progressBar.style.width =
                "100%";


            if (
                Array.isArray(
                    job.files
                )

                &&

                job.files.length > 0
            ) {

                filesSection.classList.remove(
                    "hidden"
                );


                renderFiles(
                    job.files,
                    job.job_code
                );
            }


            updateExpiration();

            break;


        case "expired":

            renderExpired();

            break;


        case "failed":

            setStatus(
                "Failed",
                "Unable to complete",
                ""
            );


            jobErrorBox.classList.remove(
                "hidden"
            );


            jobErrorText.textContent =
                job.error_message
                || "Unknown error.";

            break;


        default:

            setStatus(
                job.status,
                "Working",
                ""
            );
    }
}


/* ===================================================== */
/* JOB POLLING */
/* ===================================================== */

async function loadCurrentJob() {

    const jobCode =
        getJobCodeFromPath();


    if (!jobCode) {

        return;
    }


    try {

        const job =
            await apiRequest(
                `/api/jobs/${jobCode}`
            );


        pollFailureCount =
            0;


        renderJob(
            job
        );


        if (
            job.status
                === "queued"

            ||

            job.status
                === "downloading"

            ||

            job.status
                === "processing"
        ) {

            schedulePoll();

        } else {

            clearPoll();
        }


    } catch (
        error
    ) {

        clearPoll();


        if (
            error.status
                === 404
        ) {

            clearFiles();


            setStatus(
                "Not found",
                "Job not found",
                ""
            );


            return;
        }


        pollFailureCount +=
            1;


        setStatus(
            "Error",
            "Unable to load",

            error.status
                ? error.message
                : "Connection problem. Retrying automatically…"
        );


        schedulePoll();
    }
}


function schedulePoll() {

    clearPoll();


    /*
     * Exponential backoff while requests keep failing;
     * the delay resets after any successful response.
     */

    const delay =
        pollFailureCount > 0

            ? Math.min(
                2000 * (2 ** pollFailureCount),
                30000
            )

            : 2000;


    pollTimer =
        window.setTimeout(
            loadCurrentJob,
            delay
        );
}


function clearPoll() {

    if (
        pollTimer
        !== null
    ) {

        window.clearTimeout(
            pollTimer
        );


        pollTimer =
            null;
    }
}


/* ===================================================== */
/* QUEUE */
/* ===================================================== */

function queueStatusLabel(
    status
) {

    switch (
        status
    ) {

        case "queued":
            return "Queued";

        case "downloading":
            return "Downloading";

        case "processing":
            return "Processing";

        case "completed":
            return "Completed";

        case "failed":
            return "Failed";

        case "expired":
            return "Expired";

        default:
            return status;
    }
}


function renderQueue(
    data
) {

    queueActive.textContent =
        data.active;


    queueWaiting.textContent =
        data.queued;


    queueTotal.textContent =
        data.total;


    currentQueuePage =
        data.page;


    queueList.innerHTML =
        "";


    data.jobs.forEach(
        (
            job
        ) => {

            const item =
                document.createElement(
                    "article"
                );


            item.className =
                "queue-item";


            const isActive =
                (
                    job.status
                    === "downloading"

                    ||

                    job.status
                    === "processing"
                );


            if (
                isActive
            ) {

                item.classList.add(
                    "active-job"
                );
            }


            const identity =
                document.createElement(
                    "div"
                );


            const code =
                document.createElement(
                    "a"
                );


            code.className =
                "queue-code";


            if (
                typeof job.job_code
                    === "string"

                &&

                isJobCode(
                    job.job_code
                )
            ) {

                code.href =
                    `/${job.job_code.toLowerCase()}?page=${currentQueuePage}`;
            }


            code.textContent =
                job.job_code;


            const meta =
                document.createElement(
                    "div"
                );


            meta.className =
                "queue-meta";


            const qualitySuffix =
                job.media_type
                    === "video"
                    ? "p"
                    : "K";


            meta.textContent =
                `${job.media_type} · ${job.quality}${qualitySuffix} · ${formatCreatedAt(job.created_at)}`;


            identity.append(
                code,
                meta
            );


            const statusBlock =
                document.createElement(
                    "div"
                );


            const status =
                document.createElement(
                    "div"
                );


            status.className =
                "queue-status";


            status.textContent =
                queueStatusLabel(
                    job.status
                );


            statusBlock.appendChild(
                status
            );


            if (
                job.status
                    === "queued"

                &&

                job.queue_position
                    !== null
            ) {

                const position =
                    document.createElement(
                        "div"
                    );


                position.className =
                    "queue-position";


                position.textContent =
                    `Position #${job.queue_position}`;


                statusBlock.appendChild(
                    position
                );
            }


            const progress =
                document.createElement(
                    "div"
                );


            progress.className =
                "queue-progress";


            const total =
                Number(
                    job.total_items
                );


            const completed =
                Number(
                    job.completed_items
                );


            if (
                total > 0
            ) {

                progress.textContent =
                    `${completed} / ${total}`;


                const mini =
                    document.createElement(
                        "div"
                    );


                mini.className =
                    "queue-mini-progress";


                const fill =
                    document.createElement(
                        "div"
                    );


                const percentage =
                    Math.min(
                        100,

                        Math.max(
                            0,

                            completed
                            / total
                            * 100
                        )
                    );


                fill.style.width =
                    `${percentage}%`;


                mini.appendChild(
                    fill
                );


                progress.appendChild(
                    mini
                );


            } else {

                progress.textContent =
                    "—";
            }


            item.append(
                identity,
                statusBlock,
                progress
            );


            queueList.appendChild(
                item
            );
        }
    );


    queuePageText.textContent =
        `Page ${data.page} / ${data.pages}`;


    queuePrevious.disabled =
        data.page <= 1;


    queueNext.disabled =
        data.page >= data.pages;


    if (
        data.pages > 1
    ) {

        queuePagination.classList.remove(
            "hidden"
        );

    } else {

        queuePagination.classList.add(
            "hidden"
        );
    }
}


async function loadQueue(
    page =
        currentQueuePage
) {

    if (
        !queueAccessWord && accessMode !== "queue"
    ) {

        window.location.href =
            "/";

        return;
    }


    /*
     * Ignore responses superseded by a newer request (page change or
     * refresh): an older page must never overwrite the current list.
     */

    const requestId =
        ++queueRequestId;


    try {

        const data =
            await apiRequest(
                `/api/queue?page=${page}`,
                {
                    headers: {
                        "X-Queue-Access":
                            queueAccessWord || ""
                    }
                }
            );


        if (
            requestId !== queueRequestId
        ) {

            return;
        }


        queueFailureCount =
            0;


        renderQueue(
            data
        );


        scheduleQueueRefresh();


    } catch (
        error
    ) {

        if (
            requestId !== queueRequestId
        ) {

            return;
        }


        if (
            error.status
                === 403
        ) {

            sessionStorage.removeItem(
                "box4one-queue-access"
            );


            queueAccessWord = null;
            accessMode = null;
            sessionStorage.removeItem("box4one-access-mode");


            window.location.href =
                "/";


            return;
        }


        queueFailureCount +=
            1;


        scheduleQueueRefresh();
    }
}


function scheduleQueueRefresh() {

    clearQueueTimer();


    /*
     * Exponential backoff while requests keep failing;
     * the delay resets after any successful response.
     */

    const delay =
        queueFailureCount > 0

            ? Math.min(
                3000 * (2 ** queueFailureCount),
                30000
            )

            : 3000;


    queueTimer =
        window.setTimeout(
            () => {

                loadQueue(
                    currentQueuePage
                );
            },
            delay
        );
}


function clearQueueTimer() {

    if (
        queueTimer
        !== null
    ) {

        window.clearTimeout(
            queueTimer
        );


        queueTimer =
            null;
    }
}


queuePrevious.addEventListener(
    "click",
    () => {

        if (
            currentQueuePage
            <= 1
        ) {

            return;
        }


        loadQueue(
            currentQueuePage
            - 1
        );
    }
);


queueNext.addEventListener(
    "click",
    () => {

        loadQueue(
            currentQueuePage
            + 1
        );
    }
);


/* ===================================================== */
/* VIEWS */
/* ===================================================== */

function setViewHidden(
    view,
    hidden
) {

    /*
     * Keep the class and the hidden attribute in sync so
     * validators and screen readers see a single active main.
     */

    view.classList.toggle(
        "hidden",
        hidden
    );


    view.hidden =
        hidden;
}


function hideAllViews() {

    setViewHidden(
        homeView,
        true
    );


    setViewHidden(
        jobView,
        true
    );


    setViewHidden(
        queueView,
        true
    );
}


function showHome() {

    hideAllViews();


    setViewHidden(
        homeView,
        false
    );


    if (
        unlocked
    ) {

        inputShell.classList.add(
            "unlocked"
        );
    }


    window.setTimeout(
        () => {

            mainInput.focus();
        },
        50
    );
}


function showJob() {

    const navigation = document.getElementById("jobNavigationLink");
    const parameters = new URLSearchParams(window.location.search);
    if (accessMode === "queue") {
        const page = Number(parameters.get("page"));
        const returnPage = Number.isSafeInteger(page) && page > 0 ? page : 1;
        navigation.href = `/queue?page=${returnPage}`;
        navigation.title = "Back to queue";
        navigation.setAttribute("aria-label", "Back to queue");
        navigation.querySelector("path").setAttribute("d", "M9 5 3 11l6 6M3 11h10a7 7 0 0 1 7 7v2");
        navigation.querySelector("path").setAttribute("fill", "none");
        navigation.querySelector("path").setAttribute("stroke", "currentColor");
        navigation.querySelector("path").setAttribute("stroke-width", "2");
        navigation.querySelector("path").setAttribute("stroke-linecap", "round");
        navigation.querySelector("path").setAttribute("stroke-linejoin", "round");
    }

    hideAllViews();


    setViewHidden(
        jobView,
        false
    );


    loadCurrentJob();


    expirationTimer =
        window.setInterval(
            updateExpiration,
            1000
        );
}


function showQueue() {

    hideAllViews();


    setViewHidden(
        queueView,
        false
    );


    const page = Number(new URLSearchParams(window.location.search).get("page"));
    loadQueue(Number.isSafeInteger(page) && page > 0 ? page : 1);
}


/* ===================================================== */
/* INITIALIZE */
/* ===================================================== */

async function initialize() {
    if (isStandaloneApp()) {
        // Never persist or reuse access words in the installed app.
        sessionStorage.removeItem("box4one-download-access");
        sessionStorage.removeItem("box4one-queue-access");
        downloadAccessWord = null;
        queueAccessWord = null;
        unlocked = false;
        accessMode = null;
        try {
            const access = await apiRequest("/api/access");
            accessMode = access.mode;
            unlocked = true;
        } catch (error) {
            if (error.status !== 403) console.warn("Unable to restore access", error);
        }
    }
    document.getElementById("homeQueueLink").classList.toggle("hidden", accessMode !== "queue");
    document.querySelectorAll(".logout-button").forEach(button => {
        button.classList.toggle("hidden", accessMode !== "queue");
    });

    const jobCode =
        getJobCodeFromPath();


    if (
        jobCode
    ) {

        if (
            window.location.pathname
                .startsWith(
                    "/job/"
                )
        ) {

            window.history
                .replaceState(
                    {},
                    "",
                    `/${jobCode}`
                );
        }


        showJob();

        return;
    }


    if (
        isQueuePath()
    ) {

        showQueue();

        return;
    }


    showHome();
}


document.addEventListener(
    "visibilitychange",
    () => {

        if (
            document.hidden
        ) {

            // Pause network polling while the app is in the background.

            clearPoll();

            clearQueueTimer();

            return;
        }


        /*
         * The app returned to the foreground:
         * refresh the active view immediately.
         */

        if (
            getJobCodeFromPath()
        ) {

            clearPoll();

            loadCurrentJob();

        } else if (
            isQueuePath()
        ) {

            clearQueueTimer();

            loadQueue(
                currentQueuePage
            );
        }
    }
);


window.addEventListener(
    "beforeunload",
    () => {

        clearPoll();

        clearQueueTimer();


        if (
            expirationTimer
            !== null
        ) {

            window.clearInterval(
                expirationTimer
            );
        }
    }
);


initialize();


async function logoutAccess() {
    try {
        await apiRequest("/api/access", {method: "DELETE"});
        ["box4one-access-mode", "box4one-download-access", "box4one-queue-access"].forEach(key => sessionStorage.removeItem(key));
        window.location.href = "/";
    } catch {
        // alert() never appears in the iOS standalone app; use the notice block.
        showNotice(
            "Не удалось выйти. Попробуйте ещё раз.",
            "",
            false
        );
    }
}
document.querySelectorAll(".logout-button").forEach(button => button.addEventListener("click", logoutAccess));


async function copyToClipboard(
    text
) {

    if (
        navigator.clipboard

        && window.isSecureContext
    ) {

        try {

            await navigator.clipboard
                .writeText(
                    text
                );


            return true;

        } catch {

            // Fall back to the legacy copy path below.
        }
    }


    try {

        const textarea =
            document.createElement(
                "textarea"
            );


        textarea.value =
            text;

        textarea.setAttribute(
            "readonly",
            ""
        );

        textarea.style.position = "fixed";
        textarea.style.top = "0";
        textarea.style.opacity = "0";
        textarea.style.pointerEvents = "none";


        document.body.appendChild(
            textarea
        );


        textarea.select();


        textarea.setSelectionRange(
            0,
            text.length
        );


        const copied =
            document.execCommand(
                "copy"
            );


        textarea.remove();


        return copied;

    } catch {

        return false;
    }
}


document.getElementById("shareJobButton").addEventListener("click", async () => {
    const code = getJobCodeFromPath();
    if (!code) return;
    const url = new URL(`/${code}`, window.location.origin).href;
    const button = document.getElementById("shareJobButton");

    if (navigator.share) {
        try {
            await navigator.share({title: "BOX4ONE", url});
            return;
        } catch (error) {
            if (error && error.name === "AbortError") return;
            // Share failed; try copying the link instead.
        }
    }

    // prompt() never appears in the iOS standalone app: copy silently.
    const copied = await copyToClipboard(url);
    button.textContent = copied ? "Link copied" : "Copy failed";
    window.setTimeout(() => {
        button.textContent = "Share";
    }, 1500);
    if (!copied) {
        showNotice(
            "Не удалось скопировать ссылку автоматически",
            `Скопируйте адрес задания вручную: ${url}`,
            false
        );
    }
});


/*
 * Shows the bottom notice block. `showIndicator` keeps the animated
 * transfer bar for real downloads and hides it for plain messages.
 */
function showNotice(
    text,
    help,
    showIndicator
) {

    document.getElementById(
        "downloadNoticeText"
    ).textContent =
        text;


    document.getElementById(
        "downloadNoticeHelp"
    ).textContent =
        help || "";


    const notice =
        document.getElementById(
            "downloadNotice"
        );


    notice.classList.toggle(
        "transfer",
        Boolean(
            showIndicator
        )
    );


    notice.classList.remove(
        "hidden"
    );
}


function showDownloadNotice() {

    showNotice(
        isIOSWebApp()
            ? "Открываем Safari…"
            : "Передача файла в iOS…",

        isIOSWebApp()
            ? "Подтвердите открытие Safari, если появится запрос. После сохранения вернитесь в BOX4ONE. Если Safari не открылся, передача не подтверждена."
            : "Дождитесь системного окна. В нём можно сохранить файл. Сайт не получает подтверждение сохранения.",

        true
    );
}

document.getElementById("dismissDownloadNotice").addEventListener("click", () => {
    document.getElementById("downloadNotice").classList.add("hidden");
});


let activeMediaPlayer = null;

function closePlayback() {
    if (activeMediaPlayer) {
        activeMediaPlayer.pause();
        activeMediaPlayer.removeAttribute("src");
        activeMediaPlayer.load();
        activeMediaPlayer = null;
    }
    document.getElementById("inlineMediaContainer").replaceChildren();
    document.getElementById("inlinePlayback").classList.add("hidden");
}

async function enterMediaFullscreen(player) {
    try {
        if (typeof player.webkitEnterFullscreen === "function") {
            player.webkitEnterFullscreen();
            return true;
        }
        if (typeof player.requestFullscreen === "function") {
            await player.requestFullscreen();
            return true;
        }
    } catch {
        // iOS may require another user gesture once metadata has loaded.
    }
    return false;
}

function playInsideApp(file) {
    if (!isPlaybackEnabled()) return;
    closePlayback();
    const panel = document.getElementById("inlinePlayback");
    const status = document.getElementById("inlinePlaybackStatus");
    const fullscreen = document.getElementById("fullscreenPlayback");
    const video = /\.mp4$/i.test(file.filename);
    const player = document.createElement(video ? "video" : "audio");
    activeMediaPlayer = player;
    document.getElementById("inlinePlaybackName").textContent = file.filename;
    panel.classList.remove("hidden");
    fullscreen.classList.toggle("hidden", !video);
    fullscreen.disabled = true;
    player.controls = true;
    player.preload = "metadata";
    player.setAttribute("playsinline", "");
    status.textContent = "Opening media…";
    let fullscreenOpened = false;
    let fullscreenPending = false;
    async function tryFullscreen() {
        if (!video || activeMediaPlayer !== player || fullscreenOpened || fullscreenPending) return;
        fullscreenPending = true;
        fullscreenOpened = await enterMediaFullscreen(player);
        fullscreenPending = false;
    }
    player.addEventListener("loadedmetadata", () => {
        if (activeMediaPlayer !== player) return;
        fullscreen.disabled = false;
        if (video) tryFullscreen();
    });
    player.addEventListener("canplay", () => {
        if (activeMediaPlayer !== player) return;
        status.textContent = "";
    });
    player.addEventListener("waiting", () => {
        if (activeMediaPlayer === player) status.textContent = "Buffering…";
    });
    player.addEventListener("error", () => {
        if (activeMediaPlayer === player) status.textContent = "Unable to play this file. It may have expired.";
    });
    const url = new URL(file.download_url, window.location.origin);
    url.searchParams.set("preview", "true");
    player.src = url.href;
    document.getElementById("inlineMediaContainer").appendChild(player);
    // Start playback during the original button gesture. Media stays in the app.
    player.play().catch(() => {
        if (activeMediaPlayer === player && !player.error) status.textContent = "Press Play in the player.";
    });
    if (video) tryFullscreen();
    panel.scrollIntoView({block: "nearest"});
}

document.getElementById("closePlayback").addEventListener("click", closePlayback);
document.getElementById("fullscreenPlayback").addEventListener("click", async () => {
    const player = activeMediaPlayer;
    if (player && !(await enterMediaFullscreen(player))) {
        document.getElementById("inlinePlaybackStatus").textContent = "Use the fullscreen control in the player.";
    }
});
window.addEventListener("pagehide", closePlayback);
