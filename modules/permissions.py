from enum import Enum
from typing import Any, List, Dict
from dataclasses import dataclass, field



class PermissionAction(Enum):

    ADMIN = 'admin'
    READ = 'read'
    START_WORKFLOW = 'start workflow'
    DEPLOY = 'deploy'
    RUN_WORKFLOW = 'run'
    CHANGE_CHECK_ERROR = 'change check error'
    FOUR_EYES_CHECK = '4-eyes check'
    CANCEL_WORKFLOW = 'cancel workflow'
    # Removes a deployment with its files (docs/features/web-ui-list-actions.md)
    DELETE_WORKFLOW = 'delete workflow'
    EDIT_CUSTOM_DATA = 'edit-custom-data'
    # Changes to the content of a deployment which is under way, e.g. the properties of its objects (docs/features/object-properties-in-web-app.md)
    EDIT_CURRENT_WORKFLOW = 'edit-current-workflow'




@dataclass
class PermissionWorkflowStages:
    stages: Dict[str, List[PermissionAction]]


@dataclass
class PermissionWorkflow:
    general: List[PermissionAction] = field(default_factory=list)
    stages: Dict[str, List[PermissionAction]] = field(default_factory=dict)


@dataclass
class Permissions:
    general: List[PermissionAction] = field(default_factory=list)
    workflows: Dict[str, PermissionWorkflow] = field(default_factory=dict)

    def __post_init__(self):
        # Check if the items in general are strings, and convert them if so
        if self.general:
            self.general = [
              PermissionAction(action) if isinstance(action, str) else action for action in self.general
            ]



@dataclass
class DetailedInfos:
    description: str = field(default_factory=str)
    mail: str = field(default_factory=str)
    extra: Dict[str, Any] = field(default_factory=dict)



@dataclass
class User:
    roles: List[str] = field(default_factory=list)
    permissions: Permissions = field(default_factory=Permissions)
    detailed_infos: DetailedInfos = field(default_factory=DetailedInfos)


@dataclass
class Role:
    permissions: Permissions = field(default_factory=Permissions)
    detailed_infos: DetailedInfos = field(default_factory=DetailedInfos)