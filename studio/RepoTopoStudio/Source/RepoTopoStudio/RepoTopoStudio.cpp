#include "RepoTopoStudio.h"
#include "Camera/CameraComponent.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/SceneComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/Canvas.h"
#include "Engine/Engine.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "HAL/PlatformFileManager.h"
#include "HAL/PlatformMisc.h"
#include "InputCoreTypes.h"
#include "Materials/MaterialInterface.h"
#include "Materials/Material.h"
#include "Misc/Base64.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "UObject/ConstructorHelpers.h"

IMPLEMENT_PRIMARY_GAME_MODULE(FDefaultGameModuleImpl, RepoTopoStudio, "RepoTopoStudio");

namespace
{
constexpr int64 MaxBytes = 32 * 1024 * 1024;
constexpr int32 MaxNodes = 10000, MaxEdges = 100000, MaxIssues = 50000, MaxPulses = 180;
const TCHAR* AxisNames[] = { TEXT("declared"), TEXT("compiled"), TEXT("tested"),
    TEXT("observed"), TEXT("decision"), TEXT("efficacy") };

bool IsHex(const FString& Value, int32 Length)
{
    if (Value.Len() != Length) return false;
    for (TCHAR C : Value)
        if (!((C >= TEXT('0') && C <= TEXT('9')) || (C >= TEXT('a') && C <= TEXT('f')))) return false;
    return true;
}

bool IsSHA(const FString& Value) { return IsHex(Value, 40); }

bool Str(const TSharedPtr<FJsonObject>& Object, const TCHAR* Key, FString& Out,
    int32 Max = 4096, bool bAllowEmpty = true)
{
    if (!Object.IsValid() || !Object->HasTypedField<EJson::String>(Key) || !Object->TryGetStringField(Key, Out) ||
        Out.Len() > Max || (!bAllowEmpty && Out.IsEmpty())) return false;
    // Reject control characters; source strings are display-only.
    for (TCHAR C : Out)
        if (C < 32 || C == 127) return false;
    return true;
}

bool Integer(const TSharedPtr<FJsonObject>& Object, const TCHAR* Key, int32& Out,
    bool bOptional = false)
{
    if (bOptional && (!Object->HasField(Key) || Object->HasTypedField<EJson::Null>(Key)))
    {
        Out = 0;
        return true;
    }
    double N = 0;
    if (!Object->HasTypedField<EJson::Number>(Key) || !Object->TryGetNumberField(Key, N) || !FMath::IsFinite(N) ||
        N < 0 || N > double(MAX_int32) || N != double(int32(N))) return false;
    Out = int32(N);
    return true;
}

bool SourcePath(const FString& Path)
{
    if (Path.IsEmpty()) return true;
    if (!FPaths::IsRelative(Path) || Path.Contains(TEXT("\\")) ||
        (Path.Len() >= 2 && Path[1] == TEXT(':'))) return false;
    TArray<FString> Parts;
    Path.ParseIntoArray(Parts, TEXT("/"), false);
    return !Parts.Contains(TEXT(".."));
}

bool ReadAxes(const TSharedPtr<FJsonObject>& Object, const FString& Revision,
    TArray<FString>& Out, bool& bObserved)
{
    bObserved = false;
    const TSharedPtr<FJsonObject>* Axes = nullptr;
    if (!Object->TryGetObjectField(TEXT("axes"), Axes) || !Axes || !Axes->IsValid()) return false;
    for (const TCHAR* Key : AxisNames)
    {
        const TSharedPtr<FJsonObject>* Axis = nullptr;
        FString State, Reason;
        if (!(*Axes)->TryGetObjectField(Key, Axis) || !Axis || !Axis->IsValid() ||
            !Str(*Axis, TEXT("state"), State, 128, false) ||
            !Str(*Axis, TEXT("reason"), Reason, 8192) ||
            (State != TEXT("proven") && State != TEXT("partial") && State != TEXT("failed") &&
             State != TEXT("absent") && State != TEXT("stale") && State != TEXT("unknown"))) return false;
        FString Line = FString::Printf(TEXT("%s: %s (%s)"), Key, *State, *Reason);
        FString Receipt, Sha, Kind, Evidence;
        if ((*Axis)->HasField(TEXT("ref")))
        {
            const TSharedPtr<FJsonObject>* Ref = nullptr;
            if (!(*Axis)->TryGetObjectField(TEXT("ref"), Ref) || !Ref || !Ref->IsValid()) return false;
            FString Path;
            if ((*Ref)->HasField(TEXT("path")))
            {
                if (!Str(*Ref, TEXT("path"), Path) || !SourcePath(Path)) return false;
                Evidence += TEXT(" path=") + Path;
            }
            if ((*Ref)->HasField(TEXT("receipt")))
            {
                if (!Str(*Ref, TEXT("receipt"), Receipt, 12, false) || !IsHex(Receipt, 12) ||
                    !Str(*Ref, TEXT("sha"), Sha, 40, false) || !IsSHA(Sha) ||
                    !Str(*Ref, TEXT("kind"), Kind, 16, false) ||
                    (Kind != TEXT("trace") && Kind != TEXT("ci") && Kind != TEXT("ablation"))) return false;
                Evidence += FString::Printf(TEXT(" receipt=%s sha=%s kind=%s"), *Receipt, *Sha, *Kind);
            }
            int32 RefLine;
            if (!Integer(*Ref, TEXT("line"), RefLine, true)) return false;
            if (RefLine) Evidence += FString::Printf(TEXT(" line=%d"), RefLine);
        }
        const bool bObservedAxis = FCString::Strcmp(Key, TEXT("observed")) == 0;
        const bool bRuntimeAxis = bObservedAxis || FCString::Strcmp(Key, TEXT("decision")) == 0 ||
            FCString::Strcmp(Key, TEXT("efficacy")) == 0;
        if (bRuntimeAxis && State == TEXT("proven") && (Receipt.IsEmpty() || Sha != Revision)) return false;
        if (bObservedAxis && State == TEXT("proven"))
        {
            // JSON numbers are doubles in this parser; refuse counts beyond exact
            // integer representation instead of displaying rounded proof totals.
            double Count = 0;
            if (!(*Axis)->HasTypedField<EJson::Number>(TEXT("count")) ||
                !(*Axis)->TryGetNumberField(TEXT("count"), Count) || !FMath::IsFinite(Count) ||
                Count < 1 || Count > 9007199254740991.0 || Count != double(int64(Count))) return false;
            bObserved = true;
            Line += FString::Printf(TEXT(" n=%lld"), static_cast<long long>(Count));
        }
        else if ((*Axis)->HasField(TEXT("count"))) return false;
        Out.Add(MoveTemp(Line));
        if (!Evidence.IsEmpty()) Out.Add(MoveTemp(Evidence));
    }
    return true;
}

bool DecodeUTF8(const TArray<uint8>& Bytes, FString& Out)
{
    if (Bytes.IsEmpty()) return false;
    FUTF8ToTCHAR Decoded(reinterpret_cast<const ANSICHAR*>(Bytes.GetData()), Bytes.Num());
    Out = FString(Decoded.Length(), Decoded.Get());
    for (TCHAR C : Out) if (C == 0) return false;
    FTCHARToUTF8 RoundTrip(*Out, Out.Len());
    return RoundTrip.Length() == Bytes.Num() &&
        FMemory::Memcmp(Bytes.GetData(), RoundTrip.Get(), Bytes.Num()) == 0;
}

float SegmentDistanceSquared(const FVector2D& P, const FVector2D& A, const FVector2D& B)
{
    const FVector2D D = B - A;
    const double L2 = D.SizeSquared();
    if (L2 <= UE_SMALL_NUMBER) return float((P - A).SizeSquared());
    const double T = FMath::Clamp(FVector2D::DotProduct(P - A, D) / L2, 0.0, 1.0);
    return float((P - (A + T * D)).SizeSquared());
}
FString OneLine(FString Value)
{
    Value.ReplaceInline(TEXT("\r"), TEXT(" "));
    Value.ReplaceInline(TEXT("\n"), TEXT(" "));
    Value.ReplaceInline(TEXT("\t"), TEXT(" "));
    return Value;
}
}

ARepoTopoGraph::ARepoTopoGraph()
{
    PrimaryActorTick.bCanEverTick = true;
    Scene = CreateDefaultSubobject<USceneComponent>(TEXT("TopologyRoot"));
    SetRootComponent(Scene);
    auto Make = [this](const TCHAR* Name)
    {
        auto* Component = CreateDefaultSubobject<UInstancedStaticMeshComponent>(Name);
        Component->SetupAttachment(Scene);
        Component->SetMobility(EComponentMobility::Movable);
        Component->SetCollisionEnabled(ECollisionEnabled::NoCollision);
        Component->SetCanEverAffectNavigation(false);
        Component->SetCastShadow(false);
        return Component;
    };
    StaticNodes = Make(TEXT("StaticNodes"));
    VerifiedNodes = Make(TEXT("VerifiedNodes"));
    IssueNodes = Make(TEXT("IssueNodes"));
    StaticEdges = Make(TEXT("StaticEdges"));
    VerifiedLinks = Make(TEXT("VerifiedLinks"));
    ProposalEdges = Make(TEXT("ProposalEdges"));
    PulseMesh = Make(TEXT("SimulationPulses"));

    static ConstructorHelpers::FObjectFinder<UStaticMesh> Sphere(TEXT("/Engine/BasicShapes/Sphere.Sphere"));
    static ConstructorHelpers::FObjectFinder<UStaticMesh> Cylinder(TEXT("/Engine/BasicShapes/Cylinder.Cylinder"));
    for (auto* C : {StaticNodes.Get(), VerifiedNodes.Get(), IssueNodes.Get(), PulseMesh.Get()})
        C->SetStaticMesh(Sphere.Object);
    for (auto* C : {StaticEdges.Get(), VerifiedLinks.Get(), ProposalEdges.Get()})
        C->SetStaticMesh(Cylinder.Object);
}

void ARepoTopoGraph::BeginPlay()
{
    Super::BeginPlay();
    const bool bSmoke = FParse::Param(FCommandLine::Get(), TEXT("RepoTopoSmokeTest"));
    const bool bRead = ReadManifest();
    if (bRead) Layout();
    const bool bReady = bRead && PopulateMeshes();
    if (bReady)
    {
        UE_LOG(LogTemp, Display, TEXT("REPOTOPO_STUDIO_MANIFEST_READY nodes=%d edges=%d issues=%d palette=%s simulation_only=true"),
            Nodes.Num(), Edges.Num(), IssueCount, bPaletteReady ? TEXT("generated") : TEXT("fallback"));
    }
    if (bSmoke)
    {
        // A cooked runtime smoke is not a GPU/render benchmark. Require the
        // generated cooked palette and a nonempty real graph before success.
        const bool bPassed = bReady && bPaletteReady && Nodes.Num() > 0 && Edges.Num() > 0;
        if (bPassed)
            UE_LOG(LogTemp, Display, TEXT("REPOTOPO_STUDIO_SMOKE_OK revision=%s nodes=%d edges=%d issues=%d"),
                *Revision, Nodes.Num(), Edges.Num(), IssueCount);
        else
            UE_LOG(LogTemp, Error, TEXT("REPOTOPO_STUDIO_SMOKE_FAILED"));
        FPlatformMisc::RequestExitWithStatus(false, static_cast<uint8>(bPassed ? 0 : 1), TEXT("RepoTopoStudioSmoke"));
    }
}

bool ARepoTopoGraph::ReadManifest()
{
    auto Refuse = [this](const TCHAR* Message)
    {
        Error = Message;
        Nodes.Reset(); Edges.Reset(); IssuesByNode.Reset();
        return false;
    };
    FString Encoded, Expected, Path;
    TArray<uint8> PathBytes;
    if (!FParse::Value(FCommandLine::Get(), TEXT("RepoTopoManifestB64="), Encoded) ||
        Encoded.Len() > 32768 || !FBase64::Decode(Encoded, PathBytes) ||
        FBase64::Encode(PathBytes) != Encoded || !DecodeUTF8(PathBytes, Path) ||
        Path.Contains(TEXT("\n")) || Path.Contains(TEXT("\r")) ||
        FPaths::IsRelative(Path) || Path.StartsWith(TEXT("\\\\")) || Path.StartsWith(TEXT("//")) ||
        !FParse::Value(FCommandLine::Get(), TEXT("RepoTopoRevision="), Expected) || !IsSHA(Expected))
        return Refuse(TEXT("Missing/invalid manifest path or revision argument."));
    for (TCHAR C : Path) if (C < 32 || C == 127) return Refuse(TEXT("Invalid manifest path."));
    // Read exactly the bounded file; no shell, HTTP, or repository-path execution.
    IPlatformFile& Platform = FPlatformFileManager::Get().GetPlatformFile();
    const int64 ExpectedSize = Platform.FileSize(*Path);
    if (ExpectedSize <= 0 || ExpectedSize > MaxBytes)
        return Refuse(TEXT("Manifest is not a bounded nonempty file."));
    TUniquePtr<IFileHandle> Handle(Platform.OpenRead(*Path));
    if (!Handle) return Refuse(TEXT("Manifest could not be opened."));
    const int64 Size = Handle->Size();
    if (Size != ExpectedSize || Size <= 0 || Size > MaxBytes) return Refuse(TEXT("Manifest exceeds the 32 MiB limit or is empty."));
    TArray<uint8> Bytes;
    Bytes.SetNumUninitialized(int32(Size));
    if (!Handle->Read(Bytes.GetData(), Size) || Handle->Size() != Size)
        return Refuse(TEXT("Manifest read failed or size changed."));
    FString Content, Schema, Flow, ReportKey;
    int32 GraphVersion = 0;
    TSharedPtr<FJsonObject> Root;
    if (!DecodeUTF8(Bytes, Content) ||
        !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Content), Root) || !Root.IsValid() ||
        !Str(Root, TEXT("schema"), Schema, 128, false) || Schema != TEXT("repotopo.studio/v1") ||
        !Str(Root, TEXT("repo"), Repo, 512, false) ||
        !Str(Root, TEXT("revision"), Revision, 40, false) || Revision != Expected ||
        !Str(Root, TEXT("flow"), Flow, 64, false) || Flow != TEXT("illustrative_static_references") ||
        !Str(Root, TEXT("report_key"), ReportKey, 64, false) || !IsHex(ReportKey, 64) ||
        !Integer(Root, TEXT("graph_version"), GraphVersion) || GraphVersion != 2)
        return Refuse(TEXT("Manifest schema or exact revision mismatch."));
    const TArray<TSharedPtr<FJsonValue>> *NodeArray = nullptr, *EdgeArray = nullptr, *IssueArray = nullptr;
    if (!Root->TryGetArrayField(TEXT("nodes"), NodeArray) || !NodeArray || NodeArray->Num() > MaxNodes ||
        !Root->TryGetArrayField(TEXT("edges"), EdgeArray) || !EdgeArray || EdgeArray->Num() > MaxEdges ||
        !Root->TryGetArrayField(TEXT("issues"), IssueArray) || !IssueArray || IssueArray->Num() > MaxIssues)
        return Refuse(TEXT("Manifest arrays missing or exceed node/edge/issue limits."));
    const TSharedPtr<FJsonObject>* Counts = nullptr;
    if (!Root->TryGetObjectField(TEXT("counts"), Counts) || !Counts || !Counts->IsValid())
        return Refuse(TEXT("Manifest counts missing."));
    int32 ModuleCount, TargetCount, StaticCount, ProposalCount, UnboundCount, RuntimeCount, ManifestIssues;
    if (!Integer(*Counts, TEXT("modules"), ModuleCount) || !Integer(*Counts, TEXT("targets"), TargetCount) ||
        !Integer(*Counts, TEXT("static_edges"), StaticCount) || !Integer(*Counts, TEXT("proposals"), ProposalCount) ||
        !Integer(*Counts, TEXT("unbound_proposals"), UnboundCount) ||
        !Integer(*Counts, TEXT("runtime_verified_edges"), RuntimeCount) ||
        !Integer(*Counts, TEXT("issues"), ManifestIssues) ||
        int64(ModuleCount) + TargetCount != NodeArray->Num() ||
        int64(StaticCount) + ProposalCount != EdgeArray->Num() ||
        ManifestIssues != IssueArray->Num())
        return Refuse(TEXT("Manifest totals mismatch."));
    int32 SeenModules = 0, SeenProposals = 0;

    TMap<FString, int32> Index;
    Nodes.Reserve(NodeArray->Num());
    for (const auto& Value : *NodeArray)
    {
        if (!Value.IsValid() || Value->Type != EJson::Object) return Refuse(TEXT("Invalid node."));
        const auto O = Value->AsObject();
        FStudioNode N;
        bool bObserved = false;
        if (!Str(O, TEXT("id"), N.Id, 2048, false) || Index.Contains(N.Id) ||
            !Str(O, TEXT("name"), N.Name, 2048, false) ||
            !Str(O, TEXT("crate"), N.Crate, 2048) || !Str(O, TEXT("kind"), N.Kind, 128, false) ||
            !Str(O, TEXT("status"), N.Status, 128, false) || !Str(O, TEXT("path"), N.Path) ||
            !SourcePath(N.Path) || !Integer(O, TEXT("lines"), N.Lines) || !ReadAxes(O, Revision, N.Axes, bObserved))
            return Refuse(TEXT("Invalid or duplicate node."));
        SeenModules += N.Kind == TEXT("module") ? 1 : 0;
        Index.Add(N.Id, Nodes.Num());
        Nodes.Add(MoveTemp(N));
    }

    if (SeenModules != ModuleCount) return Refuse(TEXT("Module count mismatch."));
    TSet<FIntPoint> StaticPairs, ProposalPairs;
    Edges.Reserve(EdgeArray->Num());
    for (const auto& Value : *EdgeArray)
    {
        if (!Value.IsValid() || Value->Type != EJson::Object) return Refuse(TEXT("Invalid edge."));
        const auto O = Value->AsObject();
        FString Source, Target;
        FStudioEdge E;
        bool bObserved = false;
        if (!Str(O, TEXT("source"), Source, 2048, false) || !Str(O, TEXT("target"), Target, 2048, false) ||
            !Index.Contains(Source) || !Index.Contains(Target) ||
            !Str(O, TEXT("kind"), E.Kind, 128, false) ||
            (E.Kind != TEXT("import") && E.Kind != TEXT("entry") && E.Kind != TEXT("proposal")) ||
            !Integer(O, TEXT("count"), E.Count) || E.Count <= 0 ||
            !O->HasTypedField<EJson::Boolean>(TEXT("cycle")) || !O->TryGetBoolField(TEXT("cycle"), E.bCycle) ||
            !O->HasTypedField<EJson::Boolean>(TEXT("runtime_verified")) ||
            !O->TryGetBoolField(TEXT("runtime_verified"), E.bRuntimeVerified) ||
            !ReadAxes(O, Revision, E.Axes, bObserved))
            return Refuse(TEXT("Invalid edge or unknown endpoint."));
        if (E.bRuntimeVerified != (E.Kind != TEXT("proposal") && bObserved) ||
            (E.Kind == TEXT("proposal") && (bObserved || E.bCycle)))
            return Refuse(TEXT("Inconsistent observed-proof or proposal status."));
        E.Source = Index.FindChecked(Source);
        E.Target = Index.FindChecked(Target);
        auto& Pairs = E.Kind == TEXT("proposal") ? ProposalPairs : StaticPairs;
        const FIntPoint Pair(E.Source, E.Target);
        if (Pairs.Contains(Pair)) return Refuse(TEXT("Duplicate graph edge."));
        Pairs.Add(Pair);
        SeenProposals += E.Kind == TEXT("proposal") ? 1 : 0;
        VerifiedEdges += E.bRuntimeVerified ? 1 : 0;
        SelfLoops += E.Source == E.Target ? 1 : 0;
        Edges.Add(MoveTemp(E));
    }

    if (SeenProposals != ProposalCount || VerifiedEdges != RuntimeCount)
        return Refuse(TEXT("Edge evidence totals mismatch."));
    for (const auto& Value : *IssueArray)
    {
        if (!Value.IsValid() || Value->Type != EJson::Object) return Refuse(TEXT("Invalid issue."));
        const auto O = Value->AsObject();
        FString Key, Node, Title, Severity, IssuePath;
        int32 Line = 0;
        bool bAccepted = false;
        const bool bGlobal = O.IsValid() && O->HasTypedField<EJson::Null>(TEXT("node"));
        if (!Str(O, TEXT("key"), Key, 4096, false) ||
            (!bGlobal && (!Str(O, TEXT("node"), Node, 2048, false) || !Index.Contains(Node))) ||
            !Str(O, TEXT("title"), Title, 4096, false) ||
            !Str(O, TEXT("severity"), Severity, 128, false) ||
            !Str(O, TEXT("path"), IssuePath) || !SourcePath(IssuePath) || !Integer(O, TEXT("line"), Line, true) ||
            !O->HasTypedField<EJson::Boolean>(TEXT("accepted")) || !O->TryGetBoolField(TEXT("accepted"), bAccepted))
            return Refuse(TEXT("Invalid issue."));
        auto& List = bGlobal ? GlobalIssues : IssuesByNode.FindOrAdd(Index.FindChecked(Node));
        List.Add(FString::Printf(
            TEXT("%s [%s%s] %s:%d"), *Title, *Severity, bAccepted ? TEXT(", accepted") : TEXT(""),
            *IssuePath, Line));
        ++IssueCount;
    }
    return true;
}

void ARepoTopoGraph::Layout()
{
    TMap<FString, TArray<int32>> Membership;
    for (int32 I = 0; I < Nodes.Num(); ++I)
    {
        FString Name = Nodes[I].Crate.IsEmpty() ? TEXT("(unassigned)") : Nodes[I].Crate;
        Membership.FindOrAdd(Name).Add(I);
    }
    TArray<FString> Names;
    Membership.GetKeys(Names);
    Names.Sort();
    int32 MaxDim = 1;
    auto CubeDim = [](int32 Count)
    {
        int32 Dim = 1;
        while (Dim * Dim * Dim < Count) ++Dim;
        return Dim;
    };
    for (const auto& Pair : Membership) MaxDim = FMath::Max(MaxDim, CubeDim(Pair.Value.Num()));
    const int32 Columns = FMath::Max(1, FMath::CeilToInt(FMath::Sqrt(float(Names.Num()))));
    const float GroupSpacing = MaxDim * 155.f + 420.f;
    FBox Bounds(ForceInit);
    for (int32 I = 0; I < Names.Num(); ++I)
    {
        auto& Indices = Membership.FindChecked(Names[I]);
        Indices.Sort([this](int32 A, int32 B) { return Nodes[A].Id < Nodes[B].Id; });
        const FVector Origin((I % Columns) * GroupSpacing, (I / Columns) * GroupSpacing, 0);
        const int32 Dim = CubeDim(Indices.Num());
        for (int32 J = 0; J < Indices.Num(); ++J)
        {
            const FVector Local(J % Dim, (J / Dim) % Dim, J / (Dim * Dim));
            Nodes[Indices[J]].Position = Origin + (Local - FVector((Dim - 1) * 0.5f)) * 155.f;
            Bounds += Nodes[Indices[J]].Position;
        }
        Groups.Add(FStudioGroup{Names[I], Origin + FVector(0, 0, Dim * 78.f + 110.f), Indices.Num()});
    }
    if (Nodes.Num() > 0)
    {
        Center = Bounds.GetCenter();
        Radius = FMath::Max(600.f, float(Bounds.GetExtent().Size()) + 200.f);
    }
}

bool ARepoTopoGraph::PopulateMeshes()
{
    auto Apply = [this](UInstancedStaticMeshComponent* Component, const TCHAR* Name)
    {
        if (!Component || !Component->GetStaticMesh()) return false;
        const FString Path = FString::Printf(TEXT("/Game/Studio/%s.%s"), Name, Name);
        UMaterialInterface* Material = LoadObject<UMaterialInterface>(nullptr, *Path);
        if (!Material)
        {
            bPaletteReady = false;
            Material = UMaterial::GetDefaultMaterial(MD_Surface);
        }
        if (!Material) return false;
        Component->SetMaterial(0, Material);
        return true;
    };
    if (!Apply(StaticNodes, TEXT("M_Static")) || !Apply(VerifiedNodes, TEXT("M_Verified")) ||
        !Apply(IssueNodes, TEXT("M_Issue")) ||
        !Apply(StaticEdges, TEXT("M_Static")) || !Apply(VerifiedLinks, TEXT("M_Verified")) ||
        !Apply(ProposalEdges, TEXT("M_Proposal")) || !Apply(PulseMesh, TEXT("M_Pulse")))
    {
        Error = TEXT("Engine BasicShapes/material resources unavailable.");
        return false;
    }

    if (!bPaletteReady) bPulses = false;
    TSet<int32> VerifiedEndpoints;
    for (const auto& Edge : Edges)
        if (Edge.bRuntimeVerified) { VerifiedEndpoints.Add(Edge.Source); VerifiedEndpoints.Add(Edge.Target); }
    TArray<FTransform> StaticNodeTransforms, VerifiedNodeTransforms, IssueNodeTransforms;
    for (int32 I = 0; I < Nodes.Num(); ++I)
    {
        auto& Transforms = IssuesByNode.Contains(I) ? IssueNodeTransforms :
            VerifiedEndpoints.Contains(I) ? VerifiedNodeTransforms : StaticNodeTransforms;
        Transforms.Add(FTransform(FQuat::Identity, Nodes[I].Position, FVector(.54f)));
    }
    StaticNodes->AddInstances(StaticNodeTransforms, false, false, false);
    VerifiedNodes->AddInstances(VerifiedNodeTransforms, false, false, false);
    IssueNodes->AddInstances(IssueNodeTransforms, false, false, false);
    TArray<FTransform> StaticLinkTransforms, VerifiedLinkTransforms, ProposalTransforms;
    TArray<int32> Drawable;
    Drawable.Reserve(Edges.Num());
    for (int32 I = 0; I < Edges.Num(); ++I)
    {
        const auto& Edge = Edges[I];
        const FVector A = Nodes[Edge.Source].Position, B = Nodes[Edge.Target].Position;
        const FVector Delta = B - A;
        if (Delta.IsNearlyZero()) continue; // self-loops retained in report, not rendered as cylinders
        const FQuat Rotation = FQuat::FindBetweenNormals(FVector::UpVector, Delta.GetSafeNormal());
        auto& Transforms = Edge.Kind == TEXT("proposal") ? ProposalTransforms :
            Edge.bRuntimeVerified ? VerifiedLinkTransforms : StaticLinkTransforms;
        Transforms.Add(FTransform(Rotation, (A + B) * .5,
            FVector(.032, .032, Delta.Size() / 100.0)));
        // Proposals remain amber static hypotheses, never animated.
        if (Edge.Kind != TEXT("proposal")) Drawable.Add(I);
    }
    StaticEdges->AddInstances(StaticLinkTransforms, false, false, false);
    VerifiedLinks->AddInstances(VerifiedLinkTransforms, false, false, false);
    ProposalEdges->AddInstances(ProposalTransforms, false, false, false);
    const int32 Count = FMath::Min(MaxPulses, Drawable.Num());
    for (int32 I = 0; I < Count; ++I)
    {
        PulseEdges.Add(Drawable[int64(I) * Drawable.Num() / Count]);
        PulseMesh->AddInstance(FTransform(FQuat::Identity, FVector::ZeroVector, FVector(.145f)));
    }
    PulseMesh->SetVisibility(bPaletteReady && bPulses);
    UpdatePulses();
    return true;
}

void ARepoTopoGraph::Tick(float DeltaSeconds)
{
    Super::Tick(DeltaSeconds);
    if (!Error.IsEmpty()) return;
    PulseMesh->SetVisibility(bPulses && bPaletteReady);
    if (!bPulses || !bPaletteReady) return;
    AnimationTime = FMath::Fmod(AnimationTime + DeltaSeconds, 400.f);
    UpdatePulses();
}

void ARepoTopoGraph::UpdatePulses()
{
    for (int32 I = 0; I < PulseEdges.Num(); ++I)
    {
        const auto& Edge = Edges[PulseEdges[I]];
        const float T = FMath::Fmod(AnimationTime * .25f + I * .618034f, 1.f);
        PulseMesh->UpdateInstanceTransform(I, FTransform(FQuat::Identity,
            FMath::Lerp(Nodes[Edge.Source].Position, Nodes[Edge.Target].Position, T), FVector(.145f)),
            false, I + 1 == PulseEdges.Num(), true);
    }
}

void ARepoTopoGraph::Pick(APlayerController* Controller, const FVector2D& Cursor)
{
    SelectedNode = SelectedEdge = INDEX_NONE;
    DetailsOffset = 0;
    if (!Controller || !Error.IsEmpty()) return;
    TArray<FVector2D> Screen;
    TBitArray<> Projected(false, Nodes.Num());
    Screen.SetNum(Nodes.Num());
    float Best = 22.f * 22.f;
    for (int32 I = 0; I < Nodes.Num(); ++I)
    {
        Projected[I] = Controller->ProjectWorldLocationToScreen(Nodes[I].Position, Screen[I]);
        if (!Projected[I]) continue;
        const float D = float((Screen[I] - Cursor).SizeSquared());
        if (D < Best) { Best = D; SelectedNode = I; }
    }
    if (SelectedNode != INDEX_NONE) return;
    Best = 9.f * 9.f;
    for (int32 I = 0; I < Edges.Num(); ++I)
    {
        const auto& E = Edges[I];
        if (!Projected[E.Source] || !Projected[E.Target]) continue;
        const float D = SegmentDistanceSquared(Cursor, Screen[E.Source], Screen[E.Target]);
        if (D < Best) { Best = D; SelectedEdge = I; }
    }
}

TArray<FString> ARepoTopoGraph::Details() const
{
    TArray<FString> Out;
    if (Nodes.IsValidIndex(SelectedNode))
    {
        const auto& N = Nodes[SelectedNode];
        Out.Add(N.Name + TEXT(" | ") + N.Crate);
        Out.Add(N.Id + TEXT(" | ") + N.Kind + TEXT(" | ") + N.Status);
        Out.Add(FString::Printf(TEXT("%s | %d lines"), *N.Path, N.Lines));
        Out.Append(N.Axes);
        if (const auto* Issues = IssuesByNode.Find(SelectedNode))
        {
            Out.Add(FString::Printf(TEXT("Issues: %d (accepted and open)"), Issues->Num()));
            for (int32 I = 0; I < FMath::Min(6, Issues->Num()); ++I) Out.Add((*Issues)[I]);
        }
    }
    else if (Edges.IsValidIndex(SelectedEdge))
    {
        const auto& E = Edges[SelectedEdge];
        Out.Add(Nodes[E.Source].Name + TEXT(" -> ") + Nodes[E.Target].Name);
        Out.Add(FString::Printf(TEXT("%s | count=%d | cycle=%s | runtime verified=%s"), *E.Kind, E.Count,
            E.bCycle ? TEXT("yes") : TEXT("no"), E.bRuntimeVerified ? TEXT("yes") : TEXT("no")));
        Out.Append(E.Axes);
    }
    else
    {
        Out.Add(TEXT("Select a node or link to inspect its evidence."));
        Out.Add(FString::Printf(TEXT("Repository-level issues: %d"), GlobalIssues.Num()));
        for (int32 I = 0; I < FMath::Min(6, GlobalIssues.Num()); ++I) Out.Add(GlobalIssues[I]);
    }
    return Out;
}

ARepoTopoPawn::ARepoTopoPawn()
{
    PrimaryActorTick.bCanEverTick = true;
    Scene = CreateDefaultSubobject<USceneComponent>(TEXT("CameraRoot"));
    SetRootComponent(Scene);
    Camera = CreateDefaultSubobject<UCameraComponent>(TEXT("OrbitCamera"));
    Camera->SetupAttachment(Scene);
    Camera->FieldOfView = 65.f;
    Camera->bUsePawnControlRotation = false;
}

void ARepoTopoPawn::BeginPlay()
{
    Super::BeginPlay();
    Topology = GetWorld()->SpawnActor<ARepoTopoGraph>();
    Recenter();
}

void ARepoTopoPawn::Recenter()
{
    if (Topology)
    {
        Focus = Topology->Center;
        Distance = FMath::Clamp(Topology->Radius * 2.4f, 700.f, 300000.f);
    }
    Yaw = -25.f;
    Pitch = -30.f;
    SetCamera();
}

void ARepoTopoPawn::SetCamera()
{
    const FRotator Rotation(Pitch, Yaw, 0.f);
    SetActorLocationAndRotation(Focus - Rotation.Vector() * Distance, Rotation);
}

void ARepoTopoPawn::Tick(float DeltaSeconds)
{
    Super::Tick(DeltaSeconds);
    auto* PC = Cast<APlayerController>(GetController());
    if (!PC) return;
    if (!bInputReady)
    {
        PC->bShowMouseCursor = true;
        FInputModeGameAndUI Mode;
        Mode.SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock);
        Mode.SetHideCursorDuringCapture(false);
        PC->SetInputMode(Mode);
        bInputReady = true;
    }
    float X, Y;
    const bool bCursor = PC->GetMousePosition(X, Y);
    if (bCursor)
    {
        const FVector2D Cursor(X, Y);
        if (bHadCursor)
        {
            const auto Delta = Cursor - LastCursor;
            if (PC->IsInputKeyDown(EKeys::RightMouseButton))
            {
                Yaw += float(Delta.X) * .23f;
                Pitch = FMath::Clamp(Pitch + float(Delta.Y) * .23f, -85.f, 85.f);
            }
            if (PC->IsInputKeyDown(EKeys::MiddleMouseButton))
                Focus += (GetActorRightVector() * -Delta.X + GetActorUpVector() * Delta.Y) * Distance * .0014;
        }
        if (PC->WasInputKeyJustPressed(EKeys::LeftMouseButton) && Topology) Topology->Pick(PC, Cursor);
        LastCursor = Cursor;
    }
    bHadCursor = bCursor;
    if (PC->WasInputKeyJustPressed(EKeys::MouseScrollUp) || PC->WasInputKeyJustPressed(EKeys::Equals)) Distance *= .85f;
    if (PC->WasInputKeyJustPressed(EKeys::MouseScrollDown) || PC->WasInputKeyJustPressed(EKeys::Hyphen)) Distance *= 1.18f;
    Distance = FMath::Clamp(Distance, 150.f, 350000.f);
    if (PC->WasInputKeyJustPressed(EKeys::Home)) Recenter();
    if (PC->WasInputKeyJustPressed(EKeys::SpaceBar) && Topology && Topology->bPaletteReady) Topology->bPulses = !Topology->bPulses;
    if (Topology && PC->WasInputKeyJustPressed(EKeys::PageDown)) Topology->DetailsOffset = FMath::Min(100000, Topology->DetailsOffset + 8);
    if (Topology && PC->WasInputKeyJustPressed(EKeys::PageUp)) Topology->DetailsOffset = FMath::Max(0, Topology->DetailsOffset - 8);
    SetCamera();
}

void ARepoTopoHUD::DrawHUD()
{
    Super::DrawHUD();
    if (!Canvas || !PlayerOwner) return;
    const auto* Pawn = Cast<ARepoTopoPawn>(PlayerOwner->GetPawn());
    const auto* Graph = Pawn ? Pawn->Graph() : nullptr;
    if (!Graph) return;
    const float W = Canvas->ClipX, H = Canvas->ClipY;
    UFont* Font = GEngine ? GEngine->GetSmallFont() : nullptr;
    if (!Font) return;
    float Y = 14.f;
    auto Label = [this, Font, &Y](FString Text, const FLinearColor& Color, float X = 16.f)
    {
        DrawText(OneLine(MoveTemp(Text)).Left(160), Color, X, Y, Font, 1.15f, false);
        Y += 19.f;
    };
    DrawRect(FLinearColor(.025f, .035f, .06f, .93f), 0, 0, W, 133);
    Label(TEXT("REPOTOPO STUDIO | Read-only topology"), FLinearColor::White);
    if (!Graph->Error.IsEmpty())
    {
        Label(Graph->Error, FLinearColor::Red);
        return;
    }
    Label(Graph->Repo + TEXT(" @ ") + Graph->Revision, FLinearColor::White);
    Label(FString::Printf(TEXT("%d nodes | %d edges (%d runtime verified, %d self-loops listed but not drawn) | %d issues"),
        Graph->Nodes.Num(), Graph->Edges.Num(), Graph->VerifiedEdges, Graph->SelfLoops, Graph->IssueCount),
        FLinearColor(.75f, .83f, .96f));
    if (Graph->bPaletteReady)
    {
        Label(TEXT("Gray: static/unverified | Green: runtime-verified edge or endpoint | Amber: proposal | Red node: issue"), FLinearColor::White);
        Label(TEXT("Blue pulses are SIMULATED movement, not live execution. Space: toggle."), FLinearColor(.30f, .72f, 1.f));
    }
    else
    {
        Label(TEXT("PALETTE UNAVAILABLE: default materials only; use evidence labels, not visual colors."), FLinearColor(1.f,.7f,.2f));
        Label(TEXT("Run Scripts/generate_studio_assets.py in the Unreal Editor. Simulation disabled."), FLinearColor::White);
    }
    Label(TEXT("Right drag: orbit | Middle drag: pan | Scroll or +/-: zoom | Left click: inspect | PgUp/PgDn: details | Home: reset"), FLinearColor::White);

    int32 ShownGroups = 0;
    for (const auto& Group : Graph->Groups)
    {
        FVector2D Pos;
        if (ShownGroups >= 48) break;
        if (!PlayerOwner->ProjectWorldLocationToScreen(Group.Center, Pos) ||
            Pos.X < 0 || Pos.X > W - 100 || Pos.Y < 140 || Pos.Y > H - 35) continue;
        DrawText(OneLine(Group.Name).Left(50) + FString::Printf(TEXT(" (%d)"), Group.Count),
            FLinearColor(.65f, .76f, .9f), float(Pos.X), float(Pos.Y), Font, 1.f, false);
        ++ShownGroups;
    }
    TArray<FString> Info;
    const int32 Wrap = FMath::Clamp(int32((W - 40.f) / 8.f), 20, 150);
    for (FString Line : Graph->Details())
    {
        Line = OneLine(MoveTemp(Line));
        for (int32 I = 0; I < Line.Len(); I += Wrap) Info.Add(Line.Mid(I, Wrap));
    }
    const float PanelHeight = FMath::Min(H - 146.f, FMath::Max(65.f, 46.f + 19.f * Info.Num()));
    if (PanelHeight > 30.f)
    {
        const int32 PageSize = FMath::Max(1, int32((PanelHeight - 42.f) / 19.f));
        const int32 Start = FMath::Clamp(Graph->DetailsOffset, 0, FMath::Max(0, Info.Num() - PageSize));
        DrawRect(FLinearColor(.025f, .035f, .06f, .94f), 0, H - PanelHeight, W, PanelHeight);
        Y = H - PanelHeight + 8.f;
        Label(FString::Printf(TEXT("Evidence lines %d-%d / %d | PgUp/PgDn"), Start + 1,
            FMath::Min(Start + PageSize, Info.Num()), Info.Num()), FLinearColor(.65f,.76f,.9f));
        for (int32 I = Start; I < FMath::Min(Start + PageSize, Info.Num()); ++I)
            Label(Info[I], FLinearColor::White);
    }
}

ARepoTopoMode::ARepoTopoMode()
{
    DefaultPawnClass = ARepoTopoPawn::StaticClass();
    HUDClass = ARepoTopoHUD::StaticClass();
}
