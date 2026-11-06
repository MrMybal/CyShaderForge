#pragma once
#include "CoreMinimal.h"
#include "Dom/JsonObject.h"
void CysfInstallRuntimeOverride();
void CysfRemoveRuntimeOverride();
TSharedRef<FJsonObject> CysfRuntimeOverrideReport();
