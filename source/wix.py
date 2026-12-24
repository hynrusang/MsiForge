from __future__ import annotations

import hashlib
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from .config import msi_language_id
from .errors import BuildFailure
from .layout import install_directory_mappings, install_file_mappings
from .metadata import PackagingMetadata
from .package import PackagePlan, guid_text
from .project import BUILD_DIR, TARGET_DIR
from .runtime import RuntimePayloadPlan


WIX_NAMESPACE = "http://wixtoolset.org/schemas/v4/wxs"
WIX_UI_NAMESPACE = "http://wixtoolset.org/schemas/v4/wxs/ui"
WIX_UTIL_NAMESPACE = "http://wixtoolset.org/schemas/v4/wxs/util"
COMPONENT_NAMESPACE = uuid.UUID("4E419C3E-2500-4588-A0DD-3E74A33D8A70")
def wix_id(prefix: str, value: str) -> str:
    return prefix + hashlib.sha1(value.encode("utf-8")).hexdigest()[:20]


def qname(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"


def _install_root_key(plan: PackagePlan) -> str:
    return "/".join(segment.casefold() for segment in plan.install_path)


def feature_for_relative(plan: PackagePlan, source_relative: Path) -> str:
    if plan.mode == "single":
        return "MainFeature"
    first = source_relative.parts[0] if source_relative.parts else ""
    for app in plan.apps:
        if app.root_relative.parts and app.root_relative.parts[0].casefold() == first.casefold():
            return wix_id("Feature_", app.key.casefold())
    return "CommonFeature"


def feature_for_runtime(plan: PackagePlan, app_key: str | None) -> str:
    if plan.mode == "single":
        return "MainFeature"
    if app_key is None:
        return "CommonFeature"
    return wix_id("Feature_", app_key.casefold())


def generate_wix_source(
    plan: PackagePlan,
    metadata: PackagingMetadata,
    runtime_plan: RuntimePayloadPlan | None = None,
    package_icon_path: Path | None = None,
) -> Path:
    ET.register_namespace("", WIX_NAMESPACE)
    ET.register_namespace("ui", WIX_UI_NAMESPACE)
    ET.register_namespace("util", WIX_UTIL_NAMESPACE)
    wix = ET.Element(qname(WIX_NAMESPACE, "Wix"))
    package = ET.SubElement(
        wix,
        qname(WIX_NAMESPACE, "Package"),
        {
            "Name": plan.name,
            "Manufacturer": plan.publisher,
            "Version": plan.version,
            "UpgradeCode": guid_text(plan.upgrade_code),
            "ProductCode": guid_text(plan.product_code),
            "Scope": "perMachine",
            "InstallerVersion": "500",
            "Compressed": "yes",
            "Language": msi_language_id(plan.culture),
        },
    )
    ET.SubElement(
        package,
        qname(WIX_NAMESPACE, "SummaryInformation"),
        {"Description": f"{plan.name} Installer", "Manufacturer": plan.publisher},
    )
    ET.SubElement(
        package,
        qname(WIX_NAMESPACE, "MediaTemplate"),
        {"EmbedCab": "yes", "CompressionLevel": "high"},
    )
    ET.SubElement(
        package,
        qname(WIX_NAMESPACE, "MajorUpgrade"),
        {
            "DowngradeErrorMessage": "!(loc.BuilderDowngradeError)",
            "AllowSameVersionUpgrades": "no",
            "Schedule": "afterInstallInitialize",
            "MigrateFeatures": "yes",
            "IgnoreLanguage": "yes",
        },
    )
    package_icon_source: Path | None = None
    package_icon_id: str | None = None
    if plan.mode == "single":
        package_icon_source = TARGET_DIR / plan.apps[0].executable_relative
        package_icon_id = "PackageIcon.exe"
    elif package_icon_path is not None:
        package_icon_source = package_icon_path
        package_icon_id = "PackageIcon.ico"

    if package_icon_source is not None and package_icon_id is not None:
        ET.SubElement(
            package,
            qname(WIX_NAMESPACE, "Icon"),
            {"Id": package_icon_id, "SourceFile": str(package_icon_source)},
        )
        ET.SubElement(
            package,
            qname(WIX_NAMESPACE, "Property"),
            {"Id": "ARPPRODUCTICON", "Value": package_icon_id},
        )

    program_files_id = (
        "ProgramFiles64Folder"
        if plan.architecture in ("x64", "arm64")
        else "ProgramFilesFolder"
    )
    standard_root = ET.SubElement(
        package,
        qname(WIX_NAMESPACE, "StandardDirectory"),
        {"Id": program_files_id},
    )
    parent_directory = standard_root
    for index, segment in enumerate(plan.install_path):
        directory_id = (
            "INSTALLFOLDER"
            if index == len(plan.install_path) - 1
            else wix_id(
                "InstallPath_",
                "/".join(part.casefold() for part in plan.install_path[: index + 1]),
            )
        )
        parent_directory = ET.SubElement(
            parent_directory,
            qname(WIX_NAMESPACE, "Directory"),
            {"Id": directory_id, "Name": segment},
        )
    install_folder = parent_directory

    if plan.start_menu_shortcut:
        program_menu = ET.SubElement(
            package,
            qname(WIX_NAMESPACE, "StandardDirectory"),
            {"Id": "ProgramMenuFolder"},
        )
        ET.SubElement(
            program_menu,
            qname(WIX_NAMESPACE, "Directory"),
            {"Id": "ApplicationProgramsFolder", "Name": plan.name},
        )
    if plan.desktop_shortcut:
        ET.SubElement(
            package,
            qname(WIX_NAMESPACE, "StandardDirectory"),
            {"Id": "DesktopFolder"},
        )

    file_mappings = install_file_mappings(plan, metadata.source_files)
    directory_mappings = install_directory_mappings(plan)

    target_destinations = {
        destination_relative.as_posix().casefold()
        for _file_path, _source_relative, destination_relative in file_mappings
    }
    runtime_payloads = []
    runtime_destinations: set[str] = set()
    if runtime_plan is not None:
        for payload in runtime_plan.payloads:
            if not payload.source_path.is_file():
                raise BuildFailure(f"VC Runtime source 파일이 없습니다: {payload.source_path}")
            key = payload.destination_relative.as_posix().casefold()
            # An explicitly supplied target file owns its install path. This lets a
            # product pin its own app-local runtime without MSI Forge overwriting it.
            if key in target_destinations:
                continue
            if key in runtime_destinations:
                raise BuildFailure(
                    f"VC Runtime payload 설치 경로가 중복되었습니다: {payload.destination_relative}"
                )
            runtime_destinations.add(key)
            runtime_payloads.append(payload)

    install_directories: set[Path] = set()
    for _file_path, _source_relative, destination_relative in file_mappings:
        parent = destination_relative.parent
        while parent != Path("."):
            install_directories.add(parent)
            parent = parent.parent
    for payload in runtime_payloads:
        parent = payload.destination_relative.parent
        while parent != Path("."):
            install_directories.add(parent)
            parent = parent.parent
    for _source_relative, destination_relative in directory_mappings:
        parent = destination_relative
        while parent != Path("."):
            install_directories.add(parent)
            parent = parent.parent

    directory_elements: dict[Path, ET.Element] = {Path("."): install_folder}
    for relative in sorted(
        install_directories,
        key=lambda path: (len(path.parts), path.as_posix().casefold()),
    ):
        parent_relative = relative.parent if relative.parent != Path("") else Path(".")
        directory_elements[relative] = ET.SubElement(
            directory_elements[parent_relative],
            qname(WIX_NAMESPACE, "Directory"),
            {"Id": wix_id("InstallDir_", relative.as_posix().casefold()), "Name": relative.name},
        )

    shortcuts_enabled = plan.start_menu_shortcut or plan.desktop_shortcut
    apps_by_executable = {app.executable_relative: app for app in plan.apps}

    component_groups: dict[str, list[str]] = {}
    install_root_key = _install_root_key(plan)

    for file_path, source_relative, destination_relative in file_mappings:
        parent_relative = (
            destination_relative.parent
            if destination_relative.parent != Path("")
            else Path(".")
        )
        destination_key = destination_relative.as_posix().casefold()
        component_id = wix_id("Component_", destination_key)
        file_id = wix_id("File_", destination_key)
        component_guid = uuid.uuid5(
            COMPONENT_NAMESPACE,
            f"{plan.upgrade_code}|{plan.architecture}|{install_root_key}|file|{destination_key}",
        )
        component = ET.SubElement(
            directory_elements[parent_relative],
            qname(WIX_NAMESPACE, "Component"),
            {"Id": component_id, "Guid": guid_text(component_guid)},
        )
        ET.SubElement(
            component,
            qname(WIX_NAMESPACE, "File"),
            {"Id": file_id, "Source": str(file_path), "KeyPath": "yes"},
        )
        feature_id = feature_for_relative(plan, source_relative)
        component_groups.setdefault(feature_id, []).append(component_id)

        app = apps_by_executable.get(source_relative)
        if app is None or not shortcuts_enabled:
            continue

        working_directory = (
            "INSTALLFOLDER"
            if parent_relative == Path(".")
            else directory_elements[parent_relative].attrib["Id"]
        )
        shortcut_registry_key = (
            f"Software\\GenericMsiBuilder\\{str(plan.upgrade_code).upper()}\\Shortcuts"
        )
        shortcut_specs: list[tuple[str, str, str]] = []
        if plan.start_menu_shortcut:
            shortcut_specs.append(("StartMenu", "ApplicationProgramsFolder", "start-menu"))
        if plan.desktop_shortcut:
            shortcut_specs.append(("Desktop", "DesktopFolder", "desktop"))

        for shortcut_name, shortcut_directory, shortcut_identity in shortcut_specs:
            shortcut_component_id = wix_id(
                f"{shortcut_name}ShortcutComponent_",
                app.key.casefold(),
            )
            shortcut_component_guid = uuid.uuid5(
                COMPONENT_NAMESPACE,
                (
                    f"{plan.upgrade_code}|{plan.architecture}|{install_root_key}|"
                    f"shortcut|{shortcut_identity}|{app.key.casefold()}"
                ),
            )
            shortcut_component = ET.SubElement(
                install_folder,
                qname(WIX_NAMESPACE, "Component"),
                {
                    "Id": shortcut_component_id,
                    "Guid": guid_text(shortcut_component_guid),
                },
            )
            ET.SubElement(
                shortcut_component,
                qname(WIX_NAMESPACE, "Shortcut"),
                {
                    "Id": wix_id(f"{shortcut_name}Shortcut_", app.key),
                    "Directory": shortcut_directory,
                    "Name": app.title,
                    "Target": f"[#{file_id}]",
                    "WorkingDirectory": working_directory,
                },
            )
            ET.SubElement(
                shortcut_component,
                qname(WIX_NAMESPACE, "RegistryValue"),
                {
                    "Root": "HKCU",
                    "Key": shortcut_registry_key,
                    "Name": shortcut_component_id,
                    "Type": "integer",
                    "Value": "1",
                    "KeyPath": "yes",
                },
            )
            component_groups.setdefault(feature_id, []).append(shortcut_component_id)

    for payload in runtime_payloads:
        destination_relative = payload.destination_relative
        parent_relative = (
            destination_relative.parent
            if destination_relative.parent != Path("")
            else Path(".")
        )
        destination_key = destination_relative.as_posix().casefold()
        component_id = wix_id("RuntimeComponent_", destination_key)
        file_id = wix_id("RuntimeFile_", destination_key)
        component_guid = uuid.uuid5(
            COMPONENT_NAMESPACE,
            f"{plan.upgrade_code}|{plan.architecture}|{install_root_key}|runtime|{destination_key}",
        )
        component = ET.SubElement(
            directory_elements[parent_relative],
            qname(WIX_NAMESPACE, "Component"),
            {"Id": component_id, "Guid": guid_text(component_guid)},
        )
        ET.SubElement(
            component,
            qname(WIX_NAMESPACE, "File"),
            {"Id": file_id, "Source": str(payload.source_path), "KeyPath": "yes"},
        )
        component_groups.setdefault(
            feature_for_runtime(plan, payload.app_key), []
        ).append(component_id)

    # 원본 target에 실제로 비어 있는 폴더는 CreateFolder component로 보존한다.
    empty_directory_features: dict[Path, set[str]] = {}
    for source_relative, destination_relative in directory_mappings:
        source_directory = TARGET_DIR / source_relative
        if any(source_directory.iterdir()) or destination_relative == Path("."):
            continue
        empty_directory_features.setdefault(destination_relative, set()).add(
            feature_for_relative(plan, source_relative)
        )

    for destination_relative, feature_ids in sorted(
        empty_directory_features.items(),
        key=lambda item: item[0].as_posix().casefold(),
    ):
        destination_key = destination_relative.as_posix().casefold()
        feature_id = next(iter(feature_ids)) if len(feature_ids) == 1 else "CommonFeature"
        component_id = wix_id("EmptyFolderComponent_", destination_key)
        component_guid = uuid.uuid5(
            COMPONENT_NAMESPACE,
            f"{plan.upgrade_code}|{plan.architecture}|{install_root_key}|empty-folder|{destination_key}",
        )
        component = ET.SubElement(
            directory_elements[destination_relative],
            qname(WIX_NAMESPACE, "Component"),
            {
                "Id": component_id,
                "Guid": guid_text(component_guid),
                "KeyPath": "yes",
            },
        )
        ET.SubElement(component, qname(WIX_NAMESPACE, "CreateFolder"))
        ET.SubElement(
            component,
            qname(WIX_NAMESPACE, "RemoveFolder"),
            {
                "Id": wix_id("RemoveEmptyFolder_", destination_key),
                "On": "uninstall",
            },
        )
        component_groups.setdefault(feature_id, []).append(component_id)

    shortcut_cleanup_component_id: str | None = None
    if plan.start_menu_shortcut:
        shortcut_cleanup_component_id = "StartMenuFolderCleanupComponent"
        cleanup_identity = (
            f"{plan.upgrade_code}|{plan.architecture}|{plan.name.casefold()}|"
            "start-menu-folder-cleanup"
        )
        cleanup_component = ET.SubElement(
            install_folder,
            qname(WIX_NAMESPACE, "Component"),
            {
                "Id": shortcut_cleanup_component_id,
                "Guid": guid_text(uuid.uuid5(COMPONENT_NAMESPACE, cleanup_identity)),
            },
        )
        ET.SubElement(
            cleanup_component,
            qname(WIX_NAMESPACE, "RegistryValue"),
            {
                "Root": "HKLM",
                "Key": f"Software\\GenericMsiBuilder\\{str(plan.upgrade_code).upper()}",
                "Name": f"StartMenuFolder_{wix_id('', cleanup_identity)}",
                "Type": "integer",
                "Value": "1",
                "KeyPath": "yes",
            },
        )
        ET.SubElement(
            cleanup_component,
            qname(WIX_NAMESPACE, "RemoveFolder"),
            {
                "Id": "RemoveApplicationProgramsFolder",
                "Directory": "ApplicationProgramsFolder",
                "On": "uninstall",
            },
        )

    uninstall_cleanup_component_id: str | None = None
    if metadata.remove_on_uninstall:
        uninstall_cleanup_component_id = "UninstallDataCleanupComponent"
        cleanup_identity = (
            f"{plan.upgrade_code}|{plan.architecture}|{plan.name.casefold()}|"
            "uninstall-data-cleanup"
        )
        cleanup_component = ET.SubElement(
            install_folder,
            qname(WIX_NAMESPACE, "Component"),
            {
                "Id": uninstall_cleanup_component_id,
                "Guid": guid_text(uuid.uuid5(COMPONENT_NAMESPACE, cleanup_identity)),
            },
        )
        ET.SubElement(
            cleanup_component,
            qname(WIX_NAMESPACE, "RegistryValue"),
            {
                "Root": "HKLM",
                "Key": f"Software\\GenericMsiBuilder\\{str(plan.upgrade_code).upper()}",
                "Name": "UninstallDataCleanup",
                "Type": "integer",
                "Value": "1",
                "KeyPath": "yes",
            },
        )
        for remove_path in metadata.remove_on_uninstall:
            property_id = wix_id("UNINSTALLDATA_", remove_path.casefold())
            ET.SubElement(
                package,
                qname(WIX_NAMESPACE, "Property"),
                {"Id": property_id, "Value": remove_path},
            )
            ET.SubElement(
                cleanup_component,
                qname(WIX_UTIL_NAMESPACE, "RemoveFolderEx"),
                {
                    "Id": wix_id("RemoveUninstallData_", remove_path.casefold()),
                    "Property": property_id,
                    "On": "uninstall",
                    "Condition": 'REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE',
                },
            )

    if plan.mode == "single":
        feature = ET.SubElement(
            package,
            qname(WIX_NAMESPACE, "Feature"),
            {"Id": "MainFeature", "Title": plan.name, "Level": "1", "AllowAbsent": "no"},
        )
        for component_id in component_groups.get("MainFeature", []):
            ET.SubElement(feature, qname(WIX_NAMESPACE, "ComponentRef"), {"Id": component_id})
        if shortcut_cleanup_component_id is not None:
            ET.SubElement(
                feature,
                qname(WIX_NAMESPACE, "ComponentRef"),
                {"Id": shortcut_cleanup_component_id},
            )
        if uninstall_cleanup_component_id is not None:
            ET.SubElement(
                feature,
                qname(WIX_NAMESPACE, "ComponentRef"),
                {"Id": uninstall_cleanup_component_id},
            )
        ET.SubElement(
            package,
            qname(WIX_UI_NAMESPACE, "WixUI"),
            {"Id": "WixUI_InstallDir", "InstallDirectory": "INSTALLFOLDER"},
        )
    else:
        common_ids = component_groups.get("CommonFeature", [])
        if (
            common_ids
            or shortcut_cleanup_component_id is not None
            or uninstall_cleanup_component_id is not None
        ):
            common = ET.SubElement(
                package,
                qname(WIX_NAMESPACE, "Feature"),
                {
                    "Id": "CommonFeature",
                    "Title": "!(loc.BuilderCommonFiles)",
                    "Level": "1",
                    "Display": "hidden",
                    "AllowAbsent": "no",
                },
            )
            for component_id in common_ids:
                ET.SubElement(common, qname(WIX_NAMESPACE, "ComponentRef"), {"Id": component_id})
            if shortcut_cleanup_component_id is not None:
                ET.SubElement(
                    common,
                    qname(WIX_NAMESPACE, "ComponentRef"),
                    {"Id": shortcut_cleanup_component_id},
                )
            if uninstall_cleanup_component_id is not None:
                ET.SubElement(
                    common,
                    qname(WIX_NAMESPACE, "ComponentRef"),
                    {"Id": uninstall_cleanup_component_id},
                )
        for app in plan.apps:
            feature_id = wix_id("Feature_", app.key.casefold())
            feature = ET.SubElement(
                package,
                qname(WIX_NAMESPACE, "Feature"),
                {
                    "Id": feature_id,
                    "Title": app.title,
                    "Description": "!(loc.BuilderFeatureDescription)",
                    "Level": "1",
                    "AllowAbsent": "yes",
                    "AllowAdvertise": "no",
                    "InstallDefault": "local",
                },
            )
            for component_id in component_groups.get(feature_id, []):
                ET.SubElement(feature, qname(WIX_NAMESPACE, "ComponentRef"), {"Id": component_id})
        ET.SubElement(package, qname(WIX_UI_NAMESPACE, "WixUI"), {"Id": "WixUI_FeatureTree"})

    ET.SubElement(package, qname(WIX_NAMESPACE, "UIRef"), {"Id": "WixUI_ErrorProgressText"})
    ET.indent(wix, space="  ")
    source_path = BUILD_DIR / "Package.wxs"
    ET.ElementTree(wix).write(source_path, encoding="utf-8", xml_declaration=True)
    return source_path
