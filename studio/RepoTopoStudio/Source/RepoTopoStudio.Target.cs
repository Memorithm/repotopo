using UnrealBuildTool;
using System.Collections.Generic;

public class RepoTopoStudioTarget : TargetRules
{
    public RepoTopoStudioTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.V5;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("RepoTopoStudio");
    }
}
