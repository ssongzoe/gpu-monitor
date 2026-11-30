const API_URL = "/api/gpus";

let pollInterval = 10000;
let lastData = null;
let openedCards = new Set();

const $ = (id) => document.getElementById(id);

const gpuIcon = `
    <svg viewBox="0 0 24 24" fill="none"
         stroke="currentColor" stroke-width="1.6"
         stroke-linecap="round">
        <rect x="3" y="5" width="18" height="13" rx="3"/>
        <circle cx="9" cy="11.5" r="3"/>
        <path d="M9 8.5v6M6 11.5h6
                 M16 9h2M16 12h2M6 18v3M9 18v3M12 18v3"/>
    </svg>
`;

function el(tag, className, text) {
    const node = document.createElement(tag);

    if (className) {
        node.className = className;
    }

    if (text !== undefined && text !== null) {
        node.textContent = String(text);
    }

    return node;
}

function percent(value) {
    if (value === null || value === undefined) {
        return "—";
    }

    return `${Math.round(value)}%`;
}

function gib(value) {
    if (value === null || value === undefined) {
        return "—";
    }

    return `${(value / 1024).toFixed(1)} GiB`;
}

function shortModel(name, index) {
    if (!name) return "GPU";

    if (name.includes("H100")) {
        return `H100 - ${index + 1}`;
    }

    if (name.includes("A100")) {
        return `A100 - ${index + 1}`;
    }

    if (name.includes("6000")) {
        return "RTX 6000";
    }

    return name.replace(/^NVIDIA\s+/, "");
}

function basename(path) {
    return path?.split("/").pop() || "확인 불가";
}

function formatElapsed(value) {
    if (!value) return "확인 불가";

    const parts = value.split("-");
    const days = parts.length === 2 ? Number(parts[0]) : 0;

    const time = parts[parts.length - 1]
        .split(":")
        .map(Number);

    const hours = time.length === 3 ? time[0] : 0;
    const minutes = time[time.length - 2];
    const seconds = time[time.length - 1];

    const result = [];

    if (days) result.push(`${days}일`);
    if (hours) result.push(`${hours}시간`);
    if (minutes) result.push(`${minutes}분`);

    if (!result.length) result.push(`${seconds}초`);

    return result.join(" ");
}

function createMetric(label, value, type = "") {
    const row = el("div", "metric");
    const track = el("div", "progress-track");
    const fill = el("div", `progress-fill ${type}`);

    const width = Number.isFinite(value)
        ? Math.max(0, Math.min(100, value))
        : 0;

    fill.style.width = `${width}%`;

    track.append(fill);

    row.append(
        el("span", "metric-label", label),
        track,
        el("span", "metric-value", percent(value))
    );

    return row;
}

function detailRow(label, value) {
    const row = el("div", "detail-row");

    row.append(
        el("span", "detail-label", label),
        el("span", "detail-value", value ?? "확인 불가")
    );

    return row;
}

function createProcess(process) {
    const card = el("div", "process-card");

    const name = process.file
        || basename(process.process_name);

    card.append(
        el("strong", "process-name", name),
        detailRow("PID", process.pid),
        detailRow("계정", process.user),
        detailRow("실행 시간", formatElapsed(process.elapsed)),
        detailRow("메모리", gib(process.memory_used))
    );

    const path = process.cwd || process.full_path;

    if (path) {
        const pathLabel = process.user_source === "command_path"
            ? "실행 환경 경로"
            : "작업 경로";

        card.append(
            el("p", "full-path", `${pathLabel}: ${path}`)
        );
    } else {
        card.append(
            el("p", "full-path", "작업 경로 확인 불가")
        );
    }

    if (process.file_path) {
        card.append(
            el("p", "full-path", `실행 파일: ${process.file_path}`)
        );
    }

    return card;
}


function createDetailToggle() {
    const toggle = el("span", "detail-toggle");

    toggle.append(
        el("span", "toggle-closed", "상세 보기"),
        el("span", "toggle-open", "접기"),
        el("span", "chevron")
    );

    return toggle;
}


function createGpuCard(gpu) {
    const status = gpu.status.toLowerCase();

    let modelClass = "";

    if (gpu.name.includes("H100")) {
        modelClass = "h100";
    } else if (gpu.name.includes("6000")) {
        modelClass = "rtx6000";
    }

    const card = el(
        "details",
        `gpu-card ${status} ${modelClass}`
    );

    card.dataset.gpuId = gpu.id;
    card.open = openedCards.has(gpu.id);

    const summary = el("summary");
    const heading = el("div", "gpu-heading");

    const icon = el("div", "gpu-icon");
    icon.innerHTML = gpuIcon;

    const title = el("div", "gpu-title");

    title.append(
        el("span", "gpu-name", shortModel(gpu.name, gpu.index)),
        el("span", "server-name", gpu.server_name)
    );

    heading.append(
        icon,
        title,
        el(
            "span",
            "gpu-index",
            `GPU ${String(gpu.index).padStart(2, "0")}`
        ),
        createDetailToggle()
    );

    summary.append(heading);

    // Active GPUs show workspace and usage bars.
    if (gpu.status !== "IDLE") {

        const workspaces = gpu.workspaces || [];

        if (workspaces.length) {
            for (const path of workspaces) {
                summary.append(el("div", "workspace", path));
            }
        } else if (gpu.status === "ACTIVE") {
            summary.append(
                el("div", "workspace", "작업 경로 확인 불가")
            );
        }

        const metrics = el("div", "metrics");

        metrics.append(
            createMetric("연산", gpu.utilization),
            createMetric("메모리", gpu.memory_percent, "memory")
        );

        summary.append(metrics);

        let caption = gpu.process_query_ok
            ? `실행 중인 프로세스 ${gpu.process_count}개`
            : "프로세스 조회 실패";

        if (gpu.unresolved_process_count > 0) {
            caption += ` · 경로 미확인 ${gpu.unresolved_process_count}개`;
        }

        summary.append(
            el("p", "process-caption", caption)
        );
    }

    // Expanded GPU details.
    const details = el("div", "gpu-details");

    details.append(
        detailRow("상태", gpu.status_label),
        detailRow("GPU 모델", gpu.name),
        detailRow("연산 사용률", percent(gpu.utilization)),
        detailRow(
            "메모리",
            `${gib(gpu.memory_used)} / ${gib(gpu.memory_total)}`
        ),
        detailRow(
            "온도",
            gpu.temperature == null
                ? "—"
                : `${gpu.temperature}°C`
        ),
        detailRow(
            "소비 전력",
            gpu.power_draw == null
                ? "—"
                : `${gpu.power_draw.toFixed(1)} W`
        )
    );

    const processes = gpu.processes || [];

    if (processes.length) {
        details.append(
            el(
                "h3",
                "process-list-title",
                `실행 중인 프로세스 (${processes.length})`
            )
        );

        for (const process of processes) {
            details.append(createProcess(process));
        }

    } else {
        details.append(
            el(
                "p",
                "process-caption",
                gpu.process_query_ok
                    ? "실행 중인 연산 프로세스 없음"
                    : "프로세스 정보를 가져올 수 없습니다."
            )
        );
    }

    card.append(summary, details);

    return card;
}

function createSection(title, gpus, emptyMessage) {
    const section = el("section", "gpu-section");
    const heading = el("div", "section-heading");

    heading.append(
        el("h2", "", title),
        el("span", "section-count", `${gpus.length}장`)
    );

    section.append(heading);

    if (!gpus.length) {
        section.append(
            el("div", "empty-state", emptyMessage)
        );
    } else {
        for (const gpu of gpus) {
            section.append(createGpuCard(gpu));
        }
    }

    return section;
}

function saveOpenedCards() {
    const cards = document.querySelectorAll(".gpu-card");

    if (cards.length) {
        openedCards = new Set(
            [...cards]
                .filter(card => card.open)
                .map(card => card.dataset.gpuId)
        );
    }
}

function setConnection(text, status = "") {
    $("live-status").className = `live-status ${status}`;
    $("live-text").textContent = text;
}

function showNotice(message) {
    $("notice").textContent = message;
    $("notice").hidden = !message;
}

function renderUnavailable(message) {
    saveOpenedCards();

    setConnection("갱신 실패", "offline");
    showNotice(message);

    $("total-count").textContent =
        lastData?.summary?.total ?? "—";

    $("active-count").textContent = "—";
    $("idle-count").textContent = "—";

    $("gpu-list").replaceChildren(
        el("div", "empty-state", "현재 GPU 상태를 확인할 수 없습니다.")
    );
}

function render(data) {
    lastData = data;

    if (data.stale) {
        renderUnavailable(
            "GPU 정보 갱신이 지연되고 있습니다. 현재 사용 가능 여부를 확인할 수 없습니다."
        );
        return;
    }

    saveOpenedCards();

    const summary = data.summary;
    const gpus = data.gpus || [];
    const slurmGroups = data.slurm_groups || [];
    const proxmoxGroups = data.proxmox_groups || [];
    const allocatedCount = summary.allocated ?? (
        (summary.slurm_allocated || 0) + (summary.proxmox_allocated || 0)
    );
    const unallocatedCount = summary.unallocated ?? (
        (summary.slurm_unallocated || 0) + (summary.proxmox_unallocated || 0)
    );
    const busyCount = summary.active + summary.occupied + allocatedCount;
    const freeCount = summary.idle + unallocatedCount;

    $("total-count").textContent = summary.total;
    $("active-count").textContent = busyCount;
    $("idle-count").textContent = freeCount;

    const updatedAt = new Date(data.updated_at);

    $("updated-at").textContent =
        "최근 갱신 " + updatedAt.toLocaleTimeString(
            "ko-KR",
            {
                hour12: false,
                timeZone: "Asia/Seoul"
            }
        );

    const serverErrors = (data.servers || []).filter(
        server => server.status !== "ONLINE"
    );

    const processErrors = gpus.some(
        gpu => !gpu.process_query_ok
    ) || slurmGroups.some(group => !group.jobs_ok);

    if (summary.unknown > 0 || serverErrors.length || processErrors) {
        setConnection("일부 조회 실패", "waiting");

        showNotice(
            `확인 불가 GPU ${summary.unknown}장 · 일부 정보 조회에 실패했습니다.`
        );
    } else {
        setConnection("실시간");
        showNotice("");
    }

    const active = gpus.filter(
        gpu => gpu.status === "ACTIVE"
    );

    const occupied = gpus.filter(
        gpu => gpu.status === "OCCUPIED"
    );

    const idle = gpus.filter(
        gpu => gpu.status === "IDLE"
    );

    const unknown = gpus.filter(
        gpu => gpu.status === "UNKNOWN"
    );

    const list = $("gpu-list");

    list.replaceChildren();

    const h100 = gpus.filter(gpu =>
        gpu.server_id === "nhn"
        && gpu.name.includes("H100")
    );

    const h100Server = (data.servers || []).find(
        server => server.server_id === "nhn"
    );

    const h100Total = h100Server?.expected_gpus || h100.length;

    const h100Idle = h100.filter(
        gpu => gpu.status === "IDLE"
    ).length;

    const h100Busy = h100.filter(gpu =>
        ["ACTIVE", "OCCUPIED"].includes(gpu.status)
    ).length;

    const h100Unknown = h100Total - h100Idle - h100Busy;

    const isH100 = gpu => h100.includes(gpu);

    const groupLocation = h100Idle > 0
        ? "idle"
        : h100Busy > 0
            ? "active"
            : "unknown";

    const h100Card = h100Total > 0
        ? createH100Group(h100, h100Total)
        : null;

    const allocationGroups = [
        ...slurmGroups.map(group => ({ group, create: createSlurmCard })),
        ...proxmoxGroups.map(group => ({ group, create: createProxmoxCard }))
    ];
    const freeGroups = allocationGroups.filter(
        ({ group }) => group.unallocated > 0
    );
    const allocatedGroups = allocationGroups.filter(
        entry => entry.group.allocated > 0 && !freeGroups.includes(entry)
    );
    const unknownGroups = allocationGroups.filter(
        entry => !freeGroups.includes(entry) && !allocatedGroups.includes(entry)
    );

    function appendSection(title, items, cards, count, note = "") {
        const section = createSection(
            title,
            items,
            "해당하는 GPU가 없습니다."
        );

        if (cards.length || note) {
            section.querySelector(".empty-state")?.remove();
        }

        for (const card of cards) {
            section.append(card);
        }

        if (note) {
            section.append(
                el("p", "group-note", note)
            );
        }

        section.querySelector(".section-count").textContent =
            `${count}장`;

        list.append(section);
    }

    // Available GPUs first
    const idleCards = [];

    if (h100Card && groupLocation === "idle") {
        idleCards.push(h100Card);
    }

    idleCards.push(...freeGroups.map(({ group, create }) => create(group)));

    appendSection(
        "사용 가능·미할당",
        idle.filter(gpu => !isH100(gpu)),
        idleCards,
        freeCount
    );

    // Active GPUs
    const activeCards = [];

    if (h100Card && groupLocation === "active") {
        activeCards.push(h100Card);
    }

    activeCards.push(...allocatedGroups.map(({ group, create }) => create(group)));

    const activeNotes = [];

    if (groupLocation === "idle" && h100Busy > 0) {
        activeNotes.push(
            `H100 사용 중 ${h100Busy}장은 위 H100 그룹에서 확인할 수 있습니다.`
        );
    }

    for (const { group } of freeGroups) {
        if (group.allocated > 0) {
            activeNotes.push(
                `${group.model} 할당 중 ${group.allocated}장은 위 그룹에서 확인할 수 있습니다.`
            );
        }
    }

    appendSection(
        "사용·할당 중",
        [...active, ...occupied].filter(gpu => !isH100(gpu)),
        activeCards,
        busyCount,
        activeNotes.join(" ")
    );

    // Unknown GPUs
    if (summary.unknown > 0) {
        const unknownCards = [];

        if (h100Card && groupLocation === "unknown") {
            unknownCards.push(h100Card);
        }

        unknownCards.push(
            ...unknownGroups.map(({ group, create }) => create(group))
        );

        const unknownNotes = [];
        if (h100Unknown > 0 && groupLocation !== "unknown") {
            unknownNotes.push("H100 미확인 GPU는 위 H100 그룹에서 확인할 수 있습니다.");
        }
        for (const { group } of [...freeGroups, ...allocatedGroups]) {
            if (group.unknown > 0) {
                unknownNotes.push(`${group.model} 미확인 ${group.unknown}장은 위 그룹에서 확인할 수 있습니다.`);
            }
        }

        appendSection(
            "확인 불가",
            unknown.filter(gpu => !isH100(gpu)),
            unknownCards,
            summary.unknown,
            unknownNotes.join(" ")
        );
    }

    for (const server of serverErrors) {
        if (allocationGroups.some(
            ({ group }) => group.server_id === server.server_id
        )) continue;
        const missing = Math.max(
            0,
            server.expected_gpus - server.detected_gpus
        );

        const message = `${server.server_name} · ${server.status_label}`
            + (missing ? ` · GPU ${missing}장 조회 불가` : "");

        list.append(el("div", "server-error", message));
    }
}

async function fetchData() {
    let nextInterval = pollInterval;

    try {
        const response = await fetch(API_URL, {
            cache: "no-store",
            signal: AbortSignal.timeout(5000)
        });

        if (response.status === 503 && !lastData) {
            setConnection("수집 중", "waiting");
            nextInterval = 2000;
            return;
        }

        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }

        const data = await response.json();

        if (!data.ready) {
            throw new Error("Not ready");
        }

        pollInterval = (data.poll_interval || 10) * 1000;
        nextInterval = pollInterval;

        $("poll-text").textContent =
            `${pollInterval / 1000}초마다 자동 갱신`;

        render(data);

    } catch (error) {
        console.error(error);

        renderUnavailable(
            "서버와 연결하지 못했습니다. 잠시 후 자동으로 다시 시도합니다."
        );

    } finally {
        setTimeout(fetchData, nextInterval);
    }
}

fetchData();


function createSlurmCard(group) {
    const status = group.allocated > 0
        ? "active"
        : group.unallocated === group.total
            ? "idle"
            : "unknown";

    const card = el("details", `gpu-card ${status} slurm-card`);

    card.dataset.gpuId = group.id;
    card.open = openedCards.has(group.id);

    const summary = el("summary");
    const heading = el("div", "gpu-heading");

    const icon = el("div", "gpu-icon");
    icon.innerHTML = gpuIcon;

    const title = el("div", "gpu-title");

    title.append(
        el("span", "gpu-name", `${group.model} - ${group.total}장`),
        el(
            "span",
            "server-name",
            `${group.server_name} · ${group.node}`
        )
    );

    heading.append(
        icon,
        title,
        el("span", "slurm-badge", "Slurm"),
        createDetailToggle()
    );

    summary.append(heading);

    const jobs = group.jobs || [];

    const paths = [...new Set(
        jobs.map(job => job.display_path).filter(Boolean)
    )];

    for (const path of paths) {
        summary.append(
            el("div", "workspace", path)
        );
    }

    const metrics = el("div", "metrics");

    const allocation = createMetric(
        "할당",
        group.allocation_percent
    );

    allocation.querySelector(".metric-value").textContent =
        group.detected
            ? `${group.allocated}/${group.total}`
            : "—";

    metrics.append(allocation);
    summary.append(metrics);

    for (const job of jobs) {
        summary.append(
            el("p", "slurm-job-name", job.name)
        );
    }

    summary.append(
        el(
            "p",
            "process-caption",
            group.jobs_ok
                ? `실행 중인 작업 ${jobs.length}개`
                : "작업 정보 조회 불가"
        )
    );

    const details = el("div", "gpu-details");

    const updated = new Date(group.updated_at)
        .toLocaleTimeString("ko-KR", {
            hour12: false,
            timeZone: "Asia/Seoul"
        });

    details.append(
        detailRow("관리 노드", group.node),
        detailRow("전체 GPU", `${group.total}장`),
        detailRow(
            "할당 GPU",
            group.detected ? `${group.allocated}장` : "확인 불가"
        ),
        detailRow("미할당 GPU", `${group.unallocated}장`),
        detailRow("확인 불가", `${group.unknown}장`),
        detailRow("연산 사용률", "조회 불가"),
        detailRow("메모리 사용량", "조회 불가"),
        detailRow("최근 갱신", updated),
        detailRow("수집 주기", `${group.poll_interval}초`)
    );

    const stateLabels = {
        RUNNING: "실행 중",
        COMPLETING: "종료 중",
        SUSPENDED: "일시 중지",
        CONFIGURING: "실행 준비 중"
    };

    if (jobs.length) {
        details.append(
            el("h3", "process-list-title", "실행 중인 작업")
        );
    }

    for (const job of jobs) {
        const jobCard = el("div", "process-card");

        jobCard.append(
            el("strong", "process-name", job.name),
            detailRow("작업 ID", job.job_id),
            detailRow(
                "상태",
                stateLabels[job.state] || "기타 상태"
            ),
            detailRow(
                "실행 시간",
                formatElapsed(job.elapsed)
            ),
            detailRow("종료 예정", job.end_time),
            el(
                "p",
                "full-path",
                `작업 경로: ${job.cwd || "확인 불가"}`
            ),
            el(
                "p",
                "full-path",
                `제출 파일: ${job.script || "확인 불가"}`
            )
        );

        details.append(jobCard);
    }

    details.append(
        el(
            "p",
            "process-caption",
            "Slurm 할당 정보입니다. 실제 GPU 연산률 및 메모리 사용률과는 다르며, 미할당 GPU도 예약이나 권한에 따라 사용이 제한될 수 있습니다."
        )
    );

    card.append(summary, details);

    return card;
}


function createH100Group(gpus, total = 8) {
    const groupId = "nhn:h100-group";

    const busy = gpus.filter(gpu =>
        ["ACTIVE", "OCCUPIED"].includes(gpu.status)
    ).length;

    const idle = gpus.filter(
        gpu => gpu.status === "IDLE"
    ).length;

    const unknown = Math.max(0, total - busy - idle);

    const card = el("details", "gpu-card h100-group");

    card.dataset.gpuId = groupId;
    card.open = openedCards.has(groupId);

    const summary = el("summary");
    const heading = el("div", "gpu-heading");

    const icon = el("div", "gpu-icon");
    icon.innerHTML = gpuIcon;

    const title = el("div", "gpu-title");

    title.append(
        el("span", "gpu-name", `H100 - ${total}장`),
        el("span", "server-name", "NHN 서버")
    );

    heading.append(
        icon,
        title,
        createDetailToggle()
    );

    summary.append(heading);

    const counts = el("div", "group-counts");

    counts.append(
        el("span", "group-count busy", `사용 중 ${busy}장`),
        el("span", "group-count free", `사용 가능 ${idle}장`)
    );

    if (unknown > 0) {
        counts.append(
            el("span", "group-count unknown", `확인 불가 ${unknown}장`)
        );
    }

    summary.append(counts);

    const metrics = el("div", "metrics");

    const usage = createMetric(
        "사용",
        total ? busy / total * 100 : null
    );

    usage.querySelector(".metric-value").textContent =
        `${busy}/${total}`;

    metrics.append(usage);
    summary.append(metrics);

    const details = el("div", "gpu-details group-details");

    details.append(
        el("h3", "process-list-title", "GPU별 상세 현황")
    );

    const order = {
        IDLE: 0,
        ACTIVE: 1,
        OCCUPIED: 2,
        UNKNOWN: 3
    };

    const sorted = [...gpus].sort((a, b) =>
        order[a.status] - order[b.status]
        || a.index - b.index
    );

    for (const gpu of sorted) {
        details.append(createGpuCard(gpu));
    }

    if (gpus.length < total) {
        details.append(
            el(
                "p",
                "process-caption",
                `GPU ${total - gpus.length}장 조회 불가`
            )
        );
    }

    card.append(summary, details);

    return card;
}


function createProxmoxCard(group) {
    const status = group.allocated > 0 ? "active"
        : group.unallocated === group.total ? "idle" : "unknown";
    const card = el("details", `gpu-card ${status} proxmox-card`);
    card.dataset.gpuId = group.id || `${group.server_id}:group`;
    card.open = openedCards.has(card.dataset.gpuId);

    const summary = el("summary");
    const heading = el("div", "gpu-heading");
    const icon = el("div", "gpu-icon");
    icon.innerHTML = gpuIcon;
    const title = el("div", "gpu-title");
    title.append(
        el("span", "gpu-name", `${group.model || "RTX 5090"} - ${group.total}장`),
        el("span", "server-name", `${group.server_name} · ${group.node}`)
    );
    heading.append(icon, title, createDetailToggle());
    summary.append(heading);

    const counts = el("div", "group-counts");
    counts.append(
        el("span", "group-count busy", `할당 중 ${group.allocated}장`),
        el("span", "group-count free", `미할당 ${group.unallocated}장`)
    );
    if (group.unknown > 0) {
        counts.append(el("span", "group-count unknown", `확인 불가 ${group.unknown}장`));
    }
    summary.append(counts);
    const metrics = el("div", "metrics");
    const allocation = createMetric("할당", group.allocation_percent);
    allocation.querySelector(".metric-value").textContent = group.unknown === group.total
        ? "—" : `${group.allocated}/${group.total}`;
    metrics.append(allocation);
    summary.append(metrics);

    const gpus = group.gpus || [];
    // Only display names of currently running VMs, not stopped VM names.
    for (const gpu of gpus) {
        if (gpu.status !== "ALLOCATED") continue;
        const names = (gpu.running_vms || []).map(vm => vm.name || `VM ${vm.vmid}`);
        if (names.length) {
            summary.append(el("div", "workspace", `${gpu.name} · ${names.join(", ")}`));
        }
    }

    const details = el("div", "gpu-details");
    details.append(el("h3", "process-list-title", "GPU별 할당 현황"));
    const labels = { ALLOCATED: "할당 중", UNALLOCATED: "미할당", UNKNOWN: "확인 불가" };
    for (const gpu of gpus) {
        const item = el("div", "process-card");
        item.append(
            el("strong", "process-name", gpu.name),
            detailRow("상태", labels[gpu.status] || "확인 불가"),
            detailRow("PCI 주소", gpu.pci_address)
        );
        if (gpu.status === "ALLOCATED") {
            for (const vm of gpu.running_vms || []) {
                item.append(detailRow("사용자", vm.name || `VM ${vm.vmid}`), detailRow("VM ID", vm.vmid));
            }
        }
        details.append(item);
    }
    if (gpus.length < group.total) {
        details.append(el("p", "process-caption", `GPU ${group.total - gpus.length}장 조회 불가`));
    }
    details.append(
        detailRow("연산 사용률", "조회 불가"),
        detailRow("메모리 사용량", "조회 불가"),
        detailRow("수집 주기", `${group.poll_interval}초`),
        el("p", "process-caption", "VM 할당 기준입니다. 미할당 상태가 실제 GPU 사용 가능 상태를 보장하지는 않습니다.")
    );
    card.append(summary, details);
    return card;
}
