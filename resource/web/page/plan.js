import { $, Fragment } from "../module.js";

const modeSelect = $("select", { id: "mode-select" }).add(
    $("option", { value: "auto", text: "자동" }),
    $("option", { value: "single", text: "단일" }),
    $("option", { value: "suite", text: "Suite" })
);
const executableSelect = $("select", { id: "executable-select" });
const layoutSelect = $("select", { id: "layout-select" }).add(
    $("option", { value: "subfolders", text: "프로그램별 하위 폴더 유지" }),
    $("option", { value: "flat", text: "패키지 루트에 파일 통합" })
);

const upgradeAuto = $("input", { id: "upgrade-code-auto", type: "checkbox" });
const upgradeManual = $("input", {
    id: "upgrade-code-manual",
    type: "text",
    class: "text-input mono",
    autocomplete: "off",
    spellcheck: "false",
    placeholder: "{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}"
});
const upgradeModeHint = $("span", { class: "upgrade-code-hint" });

const iconImage = $("img", { class: "icon-image", alt: "선택한 패키지 아이콘" });
iconImage.node.hidden = true;
const iconPlaceholder = $("span", { class: "icon-placeholder", text: "+" });
const iconPicker = $("button", {
    id: "icon-picker",
    type: "button",
    class: "icon-picker",
    title: "Suite MSI에 사용할 .ico 파일을 선택합니다. target 밖의 파일을 선택해 주세요."
}).add(iconPlaceholder, iconImage);
const iconFileName = $("span", { class: "icon-file-name", text: "아이콘 선택" });

const field = (label, control, title) => $("label", { class: "field", title }).add(
    $("span", { class: "field-label", text: label }),
    control
);

const modeField = field("모드", modeSelect, "자동은 target 구조를 분석해 단일 또는 Suite 모드로 판정합니다.");
const executableField = field(
    "주 실행 파일",
    executableSelect,
    "단일 모드에서 주 실행 파일을 자동 판정할 수 없을 때 선택합니다."
);
const layoutField = field(
    "Suite 설치 배치",
    layoutSelect,
    "설치 배치 선택은 ProductCode에 반영되는 패키지 identity 일부입니다."
);
const iconField = $("div", { class: "field icon-field" }).add(
    $("span", { class: "field-label", text: "패키지 아이콘" }),
    iconPicker,
    iconFileName
);

const upgradeCodeControl = $("div", { class: "upgrade-code-control" }).add(
    $("label", { class: "upgrade-code-toggle" }).add(
        upgradeAuto,
        $("span", { text: "패키지 이름으로 UpgradeCode 자동 생성" })
    ),
    upgradeModeHint,
    field(
        "수동 UpgradeCode",
        upgradeManual,
        "자동 생성을 끄면 이 값을 사용합니다. 자동 모드로 전환해도 마지막 수동값은 보존됩니다."
    )
);

const noOptions = $("div", { class: "mode-options mode-options-empty" }).add(
    $("span", { class: "mode-hint", text: "자동 분석 결과에 맞는 옵션이 표시됩니다." })
);
const singleOptions = $("div", { class: "mode-options single-options" }).add(executableField);
const suiteOptions = $("div", { class: "mode-options suite-options" }).add(layoutField, iconField);

const NoModeOptions = new Fragment("mode-options", noOptions);
const SingleModeOptions = new Fragment("mode-options", singleOptions);
const SuiteModeOptions = new Fragment("mode-options", suiteOptions);

const refreshButton = $("button", { type: "button", class: "button secondary", text: "다시 분석" });
const buildButton = $("button", { type: "button", class: "button primary", text: "MSI 빌드", disabled: true });
const analysisContent = $("div", { class: "analysis-content empty" }).add(
    $("p", { text: "패키지 분석을 기다리고 있습니다." })
);

const controls = $("section", { class: "card controls-card" }).add(
    $("div", { class: "compact-heading" }).add(
        $("div").add(
            $("p", { class: "eyebrow", text: "패키지 입력" }),
            $("h2", { text: "빌드 옵션" })
        )
    ),
    $("div", { class: "control-grid" }).add(
        modeField,
        $("div", { class: "mode-options-slot" }).add(
            $("fragment", { rid: "mode-options" })
        )
    ),
    upgradeCodeControl
);

const actions = $("div", { class: "page-actions" }).add(refreshButton, buildButton);

const analysis = $("section", { class: "card analysis-card" }).add(
    $("div", { class: "compact-heading analysis-heading" }).add(
        $("div").add(
            $("p", { class: "eyebrow", text: "패키지 계획" }),
            $("h2", { text: "분석" })
        )
    ),
    analysisContent
);

const page = $("section", { class: "workspace-page plan-page" }).add(controls, analysis);

export const PlanPage = new Fragment("workspace", page);
export const PlanActions = new Fragment("page-actions", actions);

export const view = {
    modeSelect,
    executableSelect,
    layoutSelect,
    upgradeAuto,
    upgradeManual,
    iconPicker,
    refreshButton,
    buildButton,
    analysisContent,
};

let controlMode = null;
let analyzing = false;
let building = false;
let buildAvailable = false;
let iconSelecting = false;

const applyControlState = () => {
    const locked = analyzing || building;
    modeSelect.node.disabled = locked;
    executableSelect.node.disabled = locked || controlMode !== "single";
    layoutSelect.node.disabled = locked || controlMode !== "suite";
    upgradeAuto.node.disabled = locked;
    upgradeManual.node.disabled = locked || upgradeAuto.node.checked;
    iconPicker.node.disabled = locked || iconSelecting || controlMode !== "suite";
    refreshButton.node.disabled = locked;
    buildButton.node.disabled = locked || !buildAvailable;
};

const addDefinition = (grid, label, value, mono = false) => {
    grid.add(
        $("div", { class: "definition-label", text: label }),
        $("div", { class: mono ? "definition-value mono" : "definition-value", text: value ?? "-" })
    );
};

const appTable = apps => $("div", { class: "app-table" }).add(
    $("div", { class: "app-row app-row-head" }).add(
        $("span", { text: "애플리케이션" }),
        $("span", { text: "실행 파일" }),
        $("span", { text: "버전" })
    ),
    ...apps.map(app => $("div", { class: "app-row" }).add(
        $("strong", { text: app.title }),
        $("code", { text: app.executable, title: app.executable }),
        $("span", { class: "app-version", text: app.fileVersion ? `EXE ${app.fileVersion}` : "-" })
    ))
);

const metadataPanel = metadata => {
    const documents = metadata?.documents ?? [];
    const mergedPaths = metadata?.removeOnUninstall ?? [];
    const panel = $("div", { class: "subsection metadata-section" }).add(
        $("div", { class: "subsection-heading" }).add(
            $("h3", { text: "인식한 metadata" }),
            $("span", { class: "count-badge", text: String(documents.length) })
        )
    );

    if (!documents.length) {
        panel.add($("p", { class: "muted", text: "인식한 packaging metadata가 없습니다." }));
        return panel;
    }

    panel.add(
        $("div", { class: "metadata-table" }).add(
            $("div", { class: "metadata-row metadata-row-head" }).add(
                $("span", { text: "파일" }),
                $("span", { text: "remove_on_uninstall" })
            ),
            ...documents.map(document => {
                const paths = document.removeOnUninstall ?? [];
                const pathText = paths.length ? paths.join(", ") : "-";
                return $("div", { class: "metadata-row" }).add(
                    $("code", { text: document.filename, title: document.filename }),
                    $("code", { text: pathText, title: pathText })
                );
            })
        ),
        $("div", { class: "metadata-merged" }).add(
            $("div", { class: "subsection-heading" }).add(
                $("h3", { text: "병합된 제거 대상" }),
                $("span", { class: "count-badge", text: String(mergedPaths.length) })
            ),
            mergedPaths.length
                ? $("div", { class: "metadata-path-list" }).add(
                    ...mergedPaths.map(path => $("code", { text: path, title: path }))
                )
                : $("p", { class: "muted", text: "병합된 remove_on_uninstall 경로가 없습니다." })
        )
    );
    return panel;
};

const runtimePanel = runtime => {
    const count = runtime.requirements.length;
    const summaryText = count
        ? `요구 ${count}개 · EXE/DLL ${runtime.scannedPeFiles}개 스캔 · ${runtime.deployment}`
        : `추가 payload 없음 · EXE/DLL ${runtime.scannedPeFiles}개 스캔`;

    const panel = $("div", { class: "runtime-panel" }).add(
        $("div", { class: "runtime-heading" }).add(
            $("div", { class: "subsection-heading" }).add(
                $("h3", { text: "VC Runtime" }),
                $("span", { class: "count-badge", text: String(count) })
            ),
            $("span", { class: "runtime-summary-text", text: summaryText })
        )
    );

    if (count) {
        panel.add(
            $("div", { class: "runtime-table" }).add(
                ...runtime.requirements.map(requirement => $("div", { class: "runtime-row" }).add(
                    $("strong", { text: requirement.displayName }),
                    $("span", { text: requirement.sourceFiles.join(", "), title: requirement.sourceFiles.join(", ") }),
                    $("code", { text: requirement.imports.join(", "), title: requirement.imports.join(", ") })
                ))
            )
        );
    } else {
        panel.add($("p", { class: "muted", text: "추가 VC Runtime payload가 필요하지 않습니다." }));
    }

    panel.add(...runtime.warnings.map(warning => $("p", { class: "warning", text: warning })));
    return panel;
};

const modeLabel = mode => ({ auto: "자동", single: "단일", suite: "Suite" }[mode] ?? mode);

export const renderExecutables = names => {
    const previous = executableSelect.node.value;
    executableSelect.reset(
        $("option", { value: "", text: "자동 선택" }),
        ...names.map(name => $("option", { value: name, text: name }))
    );
    if (["", ...names].includes(previous)) executableSelect.node.value = previous;
};

export const renderControlMode = mode => {
    controlMode = mode;
    if (mode === "single") SingleModeOptions.launch();
    else if (mode === "suite") SuiteModeOptions.launch();
    else NoModeOptions.launch();
    applyControlState();
};

export const renderUpgradeCodeSettings = settings => {
    upgradeAuto.node.checked = settings?.automatic !== false;
    upgradeManual.node.value = settings?.manualValue ?? "";
    upgradeModeHint.set({
        text: upgradeAuto.node.checked
            ? "자동 모드 · package.name별로 고유한 UpgradeCode를 생성합니다."
            : "수동 모드 · 저장된 UpgradeCode를 사용합니다."
    });
    applyControlState();
};

export const updateUpgradeCodeMode = () => {
    upgradeModeHint.set({
        text: upgradeAuto.node.checked
            ? "자동 모드 · package.name별로 고유한 UpgradeCode를 생성합니다."
            : "수동 모드 · 저장된 UpgradeCode를 사용합니다."
    });
    applyControlState();
};

export const renderPackageIcon = icon => {
    if (icon?.preview) {
        iconImage.node.src = icon.preview;
        iconImage.node.hidden = false;
        iconPlaceholder.node.hidden = true;
        iconFileName.set({ text: icon.filename || "선택한 아이콘" });
    } else {
        iconImage.node.removeAttribute("src");
        iconImage.node.hidden = true;
        iconPlaceholder.node.hidden = false;
        iconFileName.set({ text: "아이콘 선택" });
    }
};

export const setIconSelecting = selecting => {
    iconSelecting = selecting;
    applyControlState();
};

export const setBuildAvailable = available => {
    buildAvailable = Boolean(available);
    applyControlState();
};

export const setAnalyzing = value => {
    analyzing = value;
    refreshButton.node.textContent = analyzing ? "분석 중..." : "다시 분석";
    applyControlState();
};

export const setBuilding = value => {
    building = value;
    applyControlState();
};

export const renderAnalysisError = message => {
    analysisContent.set({ class: "analysis-content error" }).reset(
        $("strong", { text: "분석 실패" }),
        $("p", { text: message })
    );
};

export const renderAnalysis = data => {
    analysisContent.set({ class: "analysis-content" });
    const summary = $("div", { class: "definition-grid" });
    addDefinition(summary, "판정 모드", modeLabel(data.resolvedMode));
    addDefinition(summary, "패키지 이름", data.name);
    addDefinition(summary, "MSI", data.outputFilename);
    addDefinition(summary, "버전", data.version);
    addDefinition(summary, "아키텍처", data.architecture);
    addDefinition(summary, "MSI 언어", data.culture);
    addDefinition(summary, "UpgradeCode", data.upgradeCode, true);
    addDefinition(summary, "ProductCode", data.productCode, true);
    addDefinition(summary, "설치 경로", data.installPath, true);
    addDefinition(summary, "설치 배치", data.installLayout);

    const apps = $("div", { class: "subsection apps-section" }).add(
        $("div", { class: "subsection-heading" }).add(
            $("h3", { text: "애플리케이션" }),
            $("span", { class: "count-badge", text: String(data.apps.length) })
        ),
        appTable(data.apps)
    );

    analysisContent.reset(summary, apps, metadataPanel(data.metadata), runtimePanel(data.runtime));
};
