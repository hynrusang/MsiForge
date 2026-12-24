import { $, Fragment } from "../module.js";

const openButton = $("button", { type: "button", class: "button secondary", text: "결과 폴더 열기", disabled: true });
const statusText = $("strong", { text: "준비" });
const statusDetail = $("span", { text: "이 세션에서 아직 빌드를 시작하지 않았습니다." });
const statusPanel = $("div", { class: "status-inline", "data-state": "idle" }).add(statusText, statusDetail);
const progressTrack = $("div", { class: "progress-track", "data-state": "idle" }).add(
    $("div", { class: "progress-bar" })
);
const outputPath = $("code", { class: "output-path", text: "아직 생성된 MSI가 없습니다." });
const logOutput = $("pre", { class: "log-output", text: "" });

const outputCard = $("section", { class: "card build-card" }).add(
    $("div", { class: "compact-heading build-heading" }).add(
        $("div").add(
            $("p", { class: "eyebrow", text: "빌드 출력" }),
            $("h2", { text: "빌드 진행" })
        )
    ),
    statusPanel,
    progressTrack,
    $("div", { class: "output-row" }).add(
        $("span", { text: "결과" }),
        outputPath
    ),
    logOutput
);

const page = $("section", { class: "workspace-page build-page" }).add(outputCard);
const actions = $("div", { class: "page-actions" }).add(openButton);

export const BuildPage = new Fragment("workspace", page);
export const BuildActions = new Fragment("page-actions", actions);

export const view = {
    openButton,
    statusPanel,
    statusText,
    statusDetail,
    progressTrack,
    outputPath,
    logOutput,
};

const completionOutput = $("code", { class: "dialog-output" });
const completionOpen = $("button", { type: "button", class: "button secondary", text: "결과 폴더 열기" });
const completionOk = $("button", { type: "button", class: "button primary", text: "확인" });
const completionDialog = $("div", { class: "dialog-backdrop" }).add(
    $("section", { class: "dialog-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "build-complete-title" }).add(
        $("p", { class: "eyebrow", text: "MSI FORGE" }),
        $("h2", { id: "build-complete-title", text: "빌드 완료" }),
        $("p", { class: "dialog-message", text: "MSI 생성이 완료되었습니다. 결과 파일을 확인한 뒤 MSI Forge를 종료해도 됩니다." }),
        completionOutput,
        $("div", { class: "dialog-actions" }).add(completionOpen, completionOk)
    )
);
completionDialog.node.hidden = true;
document.body.appendChild(completionDialog.node);

export const setStatus = (title, detail = "", state = "idle") => {
    statusText.set({ text: title });
    statusDetail.set({ text: detail });
    statusPanel.set({ "data-state": state });
    progressTrack.set({ "data-state": state });
};

export const clearLog = () => logOutput.set({ text: "" });

export const appendLog = text => {
    if (!text) return;
    logOutput.node.textContent += text;
    logOutput.node.scrollTop = logOutput.node.scrollHeight;
};

export const hideCompletion = () => {
    completionDialog.node.hidden = true;
};

export const showCompletion = (path, onOpen) => {
    completionOutput.set({ text: path || "MSI 생성 완료" });
    completionOpen.set({ onclick: async () => {
        hideCompletion();
        await onOpen();
    } });
    completionOk.set({ onclick: hideCompletion });
    completionDialog.node.hidden = false;
};
