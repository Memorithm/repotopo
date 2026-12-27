#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "GameFramework/GameModeBase.h"
#include "GameFramework/HUD.h"
#include "GameFramework/Pawn.h"
#include "RepoTopoStudio.generated.h"

class UCameraComponent;
class UInstancedStaticMeshComponent;
class USceneComponent;

struct FStudioNode
{
    FString Id, Name, Crate, Kind, Status, Path;
    int32 Lines = 0;
    FVector Position = FVector::ZeroVector;
    TArray<FString> Axes;
};

struct FStudioEdge
{
    int32 Source = INDEX_NONE, Target = INDEX_NONE;
    FString Kind;
    int32 Count = 0;
    bool bCycle = false, bRuntimeVerified = false;
    TArray<FString> Axes;
};

struct FStudioGroup
{
    FString Name;
    FVector Center = FVector::ZeroVector;
    int32 Count = 0;
};

UCLASS()
class REPOTOPOSTUDIO_API ARepoTopoGraph : public AActor
{
    GENERATED_BODY()

public:
    ARepoTopoGraph();
    virtual void BeginPlay() override;
    virtual void Tick(float DeltaSeconds) override;
    void Pick(APlayerController* Controller, const FVector2D& Cursor);
    TArray<FString> Details() const;

    FString Repo, Revision, Error;
    TArray<FStudioNode> Nodes;
    TArray<FStudioEdge> Edges;
    TArray<FStudioGroup> Groups;
    TMap<int32, TArray<FString>> IssuesByNode;
    TArray<FString> GlobalIssues;
    int32 IssueCount = 0, VerifiedEdges = 0, SelfLoops = 0;
    FVector Center = FVector::ZeroVector;
    float Radius = 1500.f;
    bool bPulses = true, bPaletteReady = true;
    int32 DetailsOffset = 0;
    int32 SelectedNode = INDEX_NONE, SelectedEdge = INDEX_NONE;

private:
    bool ReadManifest();
    bool PopulateMeshes();
    void Layout();
    void UpdatePulses();
    TArray<int32> PulseEdges;
    float AnimationTime = 0.f;

    UPROPERTY() TObjectPtr<USceneComponent> Scene;
    UPROPERTY() TObjectPtr<UInstancedStaticMeshComponent> StaticNodes;
    UPROPERTY() TObjectPtr<UInstancedStaticMeshComponent> VerifiedNodes;
    UPROPERTY() TObjectPtr<UInstancedStaticMeshComponent> IssueNodes;
    UPROPERTY() TObjectPtr<UInstancedStaticMeshComponent> StaticEdges;
    UPROPERTY() TObjectPtr<UInstancedStaticMeshComponent> VerifiedLinks;
    UPROPERTY() TObjectPtr<UInstancedStaticMeshComponent> ProposalEdges;
    UPROPERTY() TObjectPtr<UInstancedStaticMeshComponent> PulseMesh;
};

UCLASS()
class REPOTOPOSTUDIO_API ARepoTopoPawn : public APawn
{
    GENERATED_BODY()
public:
    ARepoTopoPawn();
    virtual void BeginPlay() override;
    virtual void Tick(float DeltaSeconds) override;
    ARepoTopoGraph* Graph() const { return Topology.Get(); }

private:
    void SetCamera();
    void Recenter();
    UPROPERTY() TObjectPtr<USceneComponent> Scene;
    UPROPERTY() TObjectPtr<UCameraComponent> Camera;
    UPROPERTY() TObjectPtr<ARepoTopoGraph> Topology;
    FVector Focus = FVector::ZeroVector;
    float Distance = 3000.f, Yaw = -25.f, Pitch = -30.f;
    FVector2D LastCursor = FVector2D::ZeroVector;
    bool bHadCursor = false;
    bool bInputReady = false;
};

UCLASS()
class REPOTOPOSTUDIO_API ARepoTopoHUD : public AHUD
{
    GENERATED_BODY()
public:
    virtual void DrawHUD() override;
};

UCLASS()
class REPOTOPOSTUDIO_API ARepoTopoMode : public AGameModeBase
{
    GENERATED_BODY()
public:
    ARepoTopoMode();
};
