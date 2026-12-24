from __future__ import annotations

import uuid

from .config import BuildConfig
from .dependency import DependencyPlan, analyze_dependencies
from .layout import validate_install_mapping
from .metadata import PackagingMetadata, analyze_packaging_metadata
from .package import PackagePlan, analyze_package


def prepare_build_inputs(
    config: BuildConfig,
    upgrade_code: uuid.UUID,
    mode: str,
    single_executable: str | None,
    install_layout: str,
) -> tuple[PackagePlan, DependencyPlan, PackagingMetadata]:
    metadata = analyze_packaging_metadata()
    plan = analyze_package(
        config,
        upgrade_code,
        mode,
        single_executable_name=single_executable,
    )
    if plan.mode == "suite":
        plan = plan.with_install_layout(install_layout)
        validate_install_mapping(plan, metadata.source_files)

    return plan, analyze_dependencies(), metadata
