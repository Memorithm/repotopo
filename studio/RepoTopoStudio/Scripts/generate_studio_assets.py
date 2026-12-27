"""Run once inside the Unreal Editor, before cooking.
Creates original generated flat-color materials and a map with a PlayerStart.
No external assets, sources, downloads or networking.
"""
import unreal

DIRECTORY = "/Game/Studio"
PALETTE = {
    "M_Static": (0.25, 0.31, 0.41),
    "M_Verified": (0.05, 0.82, 0.36),
    "M_Proposal": (1.0, 0.56, 0.08),
    "M_Issue": (1.0, 0.13, 0.16),
    "M_Pulse": (0.30, 0.72, 1.0),
}
tools = unreal.AssetToolsHelpers.get_asset_tools()
unreal.EditorAssetLibrary.make_directory(DIRECTORY)
for name, rgb in PALETTE.items():
    path = f"{DIRECTORY}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        material = unreal.EditorAssetLibrary.load_asset(path)
        if not isinstance(material, unreal.Material):
            raise RuntimeError(f"Unexpected existing Studio resource: {path}")
        continue  # never overwrite an existing asset
    material = tools.create_asset(name, DIRECTORY, unreal.Material, unreal.MaterialFactoryNew())
    if not material:
        raise RuntimeError(f"Could not create {path}")
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    # Cook the shader permutation needed by UInstancedStaticMeshComponent.
    material.set_editor_property("used_with_instanced_static_meshes", True)
    const = unreal.MaterialEditingLibrary.create_material_expression(
        material, unreal.MaterialExpressionConstant3Vector, -300, 0)
    const.set_editor_property("constant", unreal.LinearColor(*rgb, 1.0))
    if not unreal.MaterialEditingLibrary.connect_material_property(
        const, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR):
        raise RuntimeError(f"Could not connect emissive color: {path}")
    unreal.MaterialEditingLibrary.recompile_material(material)
    if not unreal.EditorAssetLibrary.save_loaded_asset(material):
        raise RuntimeError(f"Could not save {path}")

level = f"{DIRECTORY}/StudioMap"
if not unreal.EditorAssetLibrary.does_asset_exist(level):
    editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not editor.new_level(level):
        raise RuntimeError("Could not create StudioMap")
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    if not actors.spawn_actor_from_class(unreal.PlayerStart, unreal.Vector(0.0, 0.0, 0.0)):
        raise RuntimeError("Could not place Studio player start")
    if not editor.save_current_level():
        raise RuntimeError("Could not save StudioMap")
unreal.log("REPOTOPO_STUDIO_EDITOR_ASSETS_READY")
