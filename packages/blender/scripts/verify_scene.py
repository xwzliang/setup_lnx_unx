"""Create and render a disposable scene from two separate Blender processes."""

import sys

import bpy


def main():
    action, path = sys.argv[sys.argv.index("--") + 1:]
    if action == "create":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.5, location=(0, 0, 1.5))
        bpy.context.object.name = "Agent verification sphere"
        bpy.ops.wm.save_as_mainfile(filepath=path)
        return

    sphere = bpy.data.objects.get("Agent verification sphere")
    if sphere is None or sphere.type != "MESH" or not sphere.data.vertices:
        raise RuntimeError("The saved test mesh was not loaded.")
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.render.resolution_x = 64
    scene.render.resolution_y = 64
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
