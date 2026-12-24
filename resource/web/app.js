import { snipe } from "./module.js";
import {
    PlanPage,
    PlanActions,
    view as planView,
    renderAnalysis,
    renderAnalysisError,
    renderControlMode,
    renderExecutables,
    renderPackageIcon,
    renderUpgradeCodeSettings,
    setAnalyzing,
    setBuilding as setPlanBuilding,
    setBuildAvailable,
    setIconSelecting,
    updateUpgradeCodeMode,
} from "./page/plan.js";
import {
    BuildPage,
    BuildActions,
    view as buildView,
    appendLog,
    clearLog,
    hideCompletion,
    setStatus as setBuildStatus,
    showCompletion,
} from "./page/build.js";

let initialized = false;
let logOffset = 0;
let pollTimer = 0;
let pollPending = false;
let completionShown = false;

const planPageButton = snipe("#page-plan");
const buildPageButton = snipe("#page-build");
const closeButton = snipe("#close-button");

const api = () => window.pywebview?.api;

const currentOptions = () => ({
    mode: planView.modeSelect.node.value,
    single_executable: planView.executableSelect.node.value || null,
    install_layout: planView.layoutSelect.node.value,
    upgrade_code_automatic: planView.upgradeAuto.node.checked,
    manual_upgrade_code: planView.upgradeManual.node.value,
});

const showPage = page => {
    document.body.dataset.page = page;
    if (page === "build") {
        BuildPage.launch();
        BuildActions.launch();
    } else {
        PlanPage.launch();
        PlanActions.launch();
    }
};

const showBuildError = (title, message) => {
    setBuildStatus(title, message, "error");
    showPage("build");
};

const refreshAnalysis = async () => {
    if (!api()) return;
    setAnalyzing(true);

    try {
        const options = currentOptions();
        const result = await api().analyze(
            options.mode,
            options.single_executable,
            options.install_layout,
            options.upgrade_code_automatic,
            options.manual_upgrade_code
        );
        if (Array.isArray(result.singleExecutables)) renderExecutables(result.singleExecutables);

        if (!result.ok) {
            renderAnalysisError(result.message);
            renderControlMode(result.controlMode ?? (options.mode === "auto" ? null : options.mode));
            setBuildAvailable(false);
            return;
        }

        renderAnalysis(result.analysis);
        renderControlMode(result.analysis.resolvedMode);
        setBuildAvailable(true);
    } finally {
        setAnalyzing(false);
    }
};

const saveUpgradeCodeSettings = async () => {
    if (!api()) return;
    const options = currentOptions();
    const result = await api().save_upgrade_code_settings(
        options.upgrade_code_automatic,
        options.manual_upgrade_code
    );
    if (!result.ok) {
        window.alert(`UpgradeCode 설정 저장 실패\n\n${result.message}`);
        return;
    }
    renderUpgradeCodeSettings(result.upgradeCode);
};

const upgradeCodeChanged = async () => {
    setBuildAvailable(false);
    updateUpgradeCodeMode();
    await saveUpgradeCodeSettings();
    await refreshAnalysis();
};

const selectPackageIcon = async () => {
    if (!api()) return;
    setIconSelecting(true);
    try {
        const result = await api().select_package_icon();
        if (!result.ok) {
            window.alert(`아이콘 선택 실패\n\n${result.message}`);
            return;
        }
        if (result.selected) renderPackageIcon(result.icon);
    } finally {
        setIconSelecting(false);
    }
};

const setBuilding = building => {
    setPlanBuilding(building);
    closeButton.node.disabled = building;
};

const pollBuildState = async () => {
    if (pollPending || !api()) return;
    pollPending = true;
    try {
        const state = await api().get_build_state(logOffset);
        appendLog(state.log);
        logOffset = state.nextLogOffset;
        setBuildStatus(
            state.building ? "MSI 빌드 중" : (state.error ? "빌드 실패" : "빌드 완료"),
            state.status,
            state.building ? "building" : (state.error ? "error" : "ready")
        );

        if (state.outputPath) {
            buildView.outputPath.set({ text: state.outputPath });
            buildView.openButton.node.disabled = false;
        } else if (!state.building && state.error) {
            buildView.outputPath.set({ text: "MSI가 생성되지 않았습니다." });
        }

        if (!state.building) {
            clearInterval(pollTimer);
            pollTimer = 0;
            setBuilding(false);
            setBuildAvailable(true);
            if (state.error) {
                showPage("build");
            } else if (state.outputPath && !completionShown) {
                completionShown = true;
                showCompletion(state.outputPath, openOutput);
            }
        }
    } finally {
        pollPending = false;
    }
};

const startBuild = async () => {
    if (!api()) return;
    setBuilding(true);
    showPage("build");
    hideCompletion();
    completionShown = false;
    clearLog();
    logOffset = 0;
    buildView.openButton.node.disabled = true;
    buildView.outputPath.set({ text: "빌드 중..." });
    setBuildStatus("빌드 시작", "패키지 입력을 준비하고 있습니다.", "building");

    const options = currentOptions();
    const result = await api().start_build(
        options.mode,
        options.single_executable,
        options.install_layout,
        options.upgrade_code_automatic,
        options.manual_upgrade_code
    );
    if (!result.ok) {
        setBuilding(false);
        setBuildAvailable(true);
        showBuildError("빌드를 시작할 수 없습니다", result.message);
        return;
    }

    pollTimer = setInterval(pollBuildState, 120);
    await pollBuildState();
};

const openOutput = async () => {
    const result = await api().open_output();
    if (!result.ok) showBuildError("결과 폴더를 열 수 없습니다", result.message);
};

const closeApp = async () => {
    const result = await api().close_app();
    if (!result.ok) showBuildError("프로그램을 닫을 수 없습니다", result.message);
};

const modeChanged = async () => {
    setBuildAvailable(false);
    const requested = planView.modeSelect.node.value;
    renderControlMode(requested === "auto" ? null : requested);
    await refreshAnalysis();
};

const initialize = async () => {
    if (initialized || !api()) return;
    initialized = true;

    planView.refreshButton.set({ onclick: refreshAnalysis });
    planView.buildButton.set({ onclick: startBuild });
    planView.iconPicker.set({ onclick: selectPackageIcon });
    buildView.openButton.set({ onclick: openOutput });
    closeButton.set({ onclick: closeApp });
    planView.modeSelect.set({ onchange: modeChanged });
    planView.executableSelect.set({ onchange: refreshAnalysis });
    planView.layoutSelect.set({ onchange: refreshAnalysis });
    planView.upgradeAuto.set({ onchange: upgradeCodeChanged });
    planView.upgradeManual.set({ onchange: upgradeCodeChanged });

    const settings = await api().get_upgrade_code_settings();
    if (!settings.ok) {
        renderAnalysisError(settings.message);
        setBuildAvailable(false);
        return;
    }

    renderUpgradeCodeSettings(settings.upgradeCode);
    renderControlMode(null);
    await refreshAnalysis();
};

planPageButton.set({ onclick: () => showPage("plan") });
buildPageButton.set({ onclick: () => showPage("build") });
showPage("plan");
window.addEventListener("pywebviewready", initialize);
