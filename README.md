# Terrain Height Toolkit

Fix object Y positions (vegetation, props, capture points, etc.) to sit on the terrain surface for **any** Portal map.

## Requirements

```
pip install zstandard numpy scipy
```

## Quick Start

```powershell
cd tools/terrain

# 1. Decompress the terrain mesh
python 1_decompress_terrain.py Badlands

# 2. Probe for AABB and vertex data (creates config JSON)
python 2_probe_terrain.py Badlands

# 3. Fix object heights in a .tscn file
python 3_fix_object_heights.py Badlands "GodotProject/levels/MP_Badlands_Custom_VegTest.tscn" --parent Vegetation
```

## Scripts

### 1_decompress_terrain.py
Finds the terrain `.scn` cache file in `GodotProject/.godot/imported/` and decompresses it from Godot's RSCC (zstandard block) format.

```
python 1_decompress_terrain.py <map_name>
```

- **Input:** Auto-discovers `MP_<map>_Terrain.glb-*.scn` in `.godot/imported/`
- **Output:** `output/<map>_terrain_decompressed.bin`
- Run with no args to list available maps.

### 2_probe_terrain.py
Scans the decompressed binary to find the AABB bounding box and vertex data layout. Tests all candidate combinations and picks the best match.

```
python 2_probe_terrain.py <map_name>
```

- **Input:** `output/<map>_terrain_decompressed.bin`
- **Output:** `output/<map>_terrain_config.json` containing:
  - `aabb_pos` / `aabb_size` — bounding box origin and dimensions
  - `vd_start` / `vd_length` / `stride` — vertex data location
  - `vertex_count` — number of terrain vertices
  - `x_range` / `y_range` / `z_range` — world-space extents

### 3_fix_object_heights.py
Reads a `.tscn` file, finds nodes with `Transform3D`, queries the terrain height at each XZ position, and updates the Y value.

```
python 3_fix_object_heights.py <map_name> <tscn_file> [options]
```

Options:
| Flag | Description |
|------|-------------|
| `--parent <name>` | Only fix nodes parented to this node (e.g. `Vegetation`, `CapturePointD`) |
| `--offset <float>` | Y offset above terrain surface (default: 0) |
| `--dry-run` | Preview changes without writing |

- Creates a `.bak` backup before modifying
- Only changes Y in the Transform3D; preserves rotation, scale, X, Z exactly

## Available Maps

Run step 1 with no arguments to see discovered maps. Known working maps:

| Map | Terrain File |
|-----|-------------|
| Badlands | `MP_Badlands_Terrain.glb-*.scn` |
| Capstone | `MP_Capstone_Terrain.glb-*.scn` |
| Eastwood | `MP_Eastwood_Terrain.glb-*.scn` |
| Granite_MainStreet | `MP_Granite_MainStreet_Terrain.glb-*.scn` |
| Limestone | `MP_Limestone_Terrain.glb-*.scn` |
| Battery | `MP_Battery_Terrain.glb-*.scn` |
| Outskirts | `MP_Outskirts_Terrain.glb-*.scn` |

## Examples

```powershell
# Fix vegetation on Capstone
python 1_decompress_terrain.py Capstone
python 2_probe_terrain.py Capstone
python 3_fix_object_heights.py Capstone "GodotProject/levels/MP_Capstone_Custom.tscn" --parent Vegetation

# Preview capture point fixes with 0.1m offset
python 3_fix_object_heights.py Capstone "GodotProject/levels/MP_Capstone_Custom.tscn" --parent CapturePointD --offset 0.1 --dry-run

# Fix ALL nodes with transforms (no parent filter)
python 3_fix_object_heights.py Badlands "GodotProject/levels/MyScene.tscn"
```

## How It Works

1. **RSCC Decompression** — Godot caches imported `.glb` meshes as zstandard-compressed `.scn` files. Step 1 decompresses these.

2. **Vertex Extraction** — Terrain vertices are stored as `uint16` UNORM16 values (X, Y, Z packed into 6 bytes per vertex). Each value maps to the AABB bounding box: `world_pos = aabb_pos + (uint16 / 65535) * aabb_size`.

3. **Spatial Query** — A KD-tree is built from the XZ positions of all terrain vertices. For each object, we query the 6 nearest terrain vertices and compute the height using inverse-distance-weighted interpolation (IDW).

4. **Transform Update** — The Y component (index 10) of each `Transform3D(...)` in the `.tscn` file is replaced with the interpolated terrain height + optional offset.

## Known Values (Badlands, validated)

```
AABB pos:  (-500.19, 53.31, -752.16)
AABB size: (1000.38, 95.87, 1000.38)
VD start:  90932
Stride:    8
Vertices:  374,505
```
