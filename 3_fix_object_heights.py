"""
Step 3: Fix object Y positions in a .tscn file to sit on the terrain surface.

Usage:
    python 3_fix_object_heights.py <map_name> <tscn_file> [--parent <parent_node>] [--offset <y_offset>] [--dry-run]

Examples:
    # Fix all vegetation to terrain in Badlands
    python 3_fix_object_heights.py Badlands "GodotProject/levels/MP_Badlands_Custom_VegTest.tscn" --parent Vegetation

    # Fix capture points with a small Y offset (0.1m above ground)
    python 3_fix_object_heights.py Capstone "GodotProject/levels/MP_Capstone_Custom.tscn" --parent CapturePointD --offset 0.1

    # Fix ALL nodes with transforms (no parent filter)
    python 3_fix_object_heights.py Badlands "GodotProject/levels/MyScene.tscn"

    # Preview changes without writing
    python 3_fix_object_heights.py Badlands "GodotProject/levels/MyScene.tscn" --dry-run

Requires: numpy, scipy
Config: reads output/<map_name>_terrain_config.json (from step 2)
Data:   reads output/<map_name>_terrain_decompressed.bin (from step 1)
"""
import struct, os, sys, re, json, argparse, shutil
import numpy as np
from scipy.spatial import cKDTree

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), 'output')


def extract_terrain_vertices(map_name):
    """Load terrain vertices using config from step 2."""
    config_path = os.path.join(OUTPUT_DIR, f'{map_name}_terrain_config.json')
    bin_path = os.path.join(OUTPUT_DIR, f'{map_name}_terrain_decompressed.bin')

    if not os.path.exists(config_path):
        print(f"ERROR: {config_path} not found. Run step 2 first:")
        print(f"  python 2_probe_terrain.py {map_name}")
        sys.exit(1)
    if not os.path.exists(bin_path):
        print(f"ERROR: {bin_path} not found. Run step 1 first:")
        print(f"  python 1_decompress_terrain.py {map_name}")
        sys.exit(1)

    with open(config_path, 'r') as f:
        config = json.load(f)

    with open(bin_path, 'rb') as f:
        data = f.read()

    aabb_pos = np.array(config['aabb_pos'])
    aabb_size = np.array(config['aabb_size'])
    vd_start = config['vd_start']
    vd_length = config['vd_length']
    stride = config['stride']
    n_verts = vd_length // stride

    print(f"Extracting {n_verts:,} terrain vertices (stride {stride})...")

    positions = np.zeros((n_verts, 3), dtype=np.float64)
    for i in range(n_verts):
        off = vd_start + i * stride
        if off + 6 > len(data):
            n_verts = i
            break
        u0, u1, u2 = struct.unpack_from('<3H', data, off)
        positions[i, 0] = aabb_pos[0] + (u0 / 65535.0) * aabb_size[0]
        positions[i, 1] = aabb_pos[1] + (u1 / 65535.0) * aabb_size[1]
        positions[i, 2] = aabb_pos[2] + (u2 / 65535.0) * aabb_size[2]

    positions = positions[:n_verts]
    print(f"Terrain X: [{positions[:,0].min():.1f}, {positions[:,0].max():.1f}]")
    print(f"Terrain Y: [{positions[:,1].min():.1f}, {positions[:,1].max():.1f}]")
    print(f"Terrain Z: [{positions[:,2].min():.1f}, {positions[:,2].max():.1f}]")
    return positions


def get_terrain_height(terrain_verts, tree_xz, qx, qz, k=6):
    """Get terrain height at (qx, qz) using IDW interpolation from K nearest vertices."""
    dists, idxs = tree_xz.query([qx, qz], k=k)

    if dists[0] > 50:
        return None  # Too far from terrain

    weights = 1.0 / (dists + 0.01) ** 2
    weights /= weights.sum()
    return float(np.sum(terrain_verts[idxs, 1] * weights))


def fix_heights(map_name, tscn_path, parent_filter=None, y_offset=0.0, dry_run=False):
    """Fix node Y positions in tscn to sit on terrain."""

    # Resolve tscn relative to project root (two dirs up from tools/terrain/)
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    if not os.path.isabs(tscn_path):
        tscn_path = os.path.join(project_root, tscn_path)

    if not os.path.exists(tscn_path):
        print(f"ERROR: {tscn_path} not found.")
        sys.exit(1)

    # Load terrain
    terrain_verts = extract_terrain_vertices(map_name)
    print("Building spatial index...")
    tree_xz = cKDTree(terrain_verts[:, [0, 2]])

    # Read tscn
    print(f"Reading {tscn_path}...")
    with open(tscn_path, 'r', encoding='utf-8') as f:
        text = f.read()

    # Build regex for nodes with Transform3D
    if parent_filter:
        # Match nodes whose parent is the specified node
        node_pattern = re.compile(
            r'(\[node name="([^"]*)" parent="' + re.escape(parent_filter)
            + r'"[^\]]*\])\s*(transform\s*=\s*Transform3D\()([^)]+)(\))',
            re.DOTALL
        )
    else:
        # Match any node with a transform
        node_pattern = re.compile(
            r'(\[node name="([^"]*)"[^\]]*\])\s*(transform\s*=\s*Transform3D\()([^)]+)(\))',
            re.DOTALL
        )

    matches = list(node_pattern.finditer(text))
    print(f"Found {len(matches)} nodes" + (f" under '{parent_filter}'" if parent_filter else ""))

    if not matches:
        print("No matching nodes found.")
        return

    # Process
    fixed_count = 0
    skipped_count = 0
    replacements = []
    changes = []

    for m in matches:
        node_name = m.group(2)
        transform_str = m.group(4)
        vals = [v.strip() for v in transform_str.split(',')]

        if len(vals) != 12:
            print(f"  WARNING: '{node_name}' has {len(vals)} transform values (expected 12), skipping")
            skipped_count += 1
            continue

        tx = float(vals[9])
        ty = float(vals[10])
        tz = float(vals[11])

        terrain_y = get_terrain_height(terrain_verts, tree_xz, tx, tz)
        if terrain_y is None:
            skipped_count += 1
            continue

        new_ty = terrain_y + y_offset
        delta = new_ty - ty

        new_vals = list(vals)
        new_vals[10] = f"{new_ty:.4f}"
        new_transform_str = ", ".join(new_vals)

        replacements.append((m.start(4), m.end(4), new_transform_str))
        changes.append((node_name, tx, tz, ty, new_ty, delta))
        fixed_count += 1

    # Report
    print(f"\n=== Results ===")
    print(f"Fixed:   {fixed_count}")
    print(f"Skipped: {skipped_count} (outside terrain)")

    if changes:
        deltas = [c[5] for c in changes]
        print(f"\nY delta: min={min(deltas):.2f}  max={max(deltas):.2f}  mean={sum(deltas)/len(deltas):.2f}")

        # Show first 10 changes
        print(f"\nSample changes (first 10):")
        for name, x, z, old_y, new_y, delta in changes[:10]:
            print(f"  {name:30s}  ({x:.1f}, {z:.1f})  Y: {old_y:.1f} -> {new_y:.1f}  (delta {delta:+.1f})")

    if dry_run:
        print(f"\n[DRY RUN] No files modified.")
        return

    # Backup
    backup_path = tscn_path + '.bak'
    if not os.path.exists(backup_path):
        shutil.copy2(tscn_path, backup_path)
        print(f"\nBackup: {backup_path}")

    # Apply replacements (reverse order to preserve offsets)
    new_text = text
    for start, end, replacement in reversed(replacements):
        new_text = new_text[:start] + replacement + new_text[end:]

    with open(tscn_path, 'w', encoding='utf-8') as f:
        f.write(new_text)

    print(f"Written: {tscn_path}")


def main():
    parser = argparse.ArgumentParser(description='Fix object Y positions to terrain height')
    parser.add_argument('map_name', help='Map name (e.g. Badlands, Capstone)')
    parser.add_argument('tscn_file', help='Path to .tscn file (relative to project root or absolute)')
    parser.add_argument('--parent', help='Only fix nodes parented to this node (e.g. Vegetation)')
    parser.add_argument('--offset', type=float, default=0.0, help='Y offset above terrain (default: 0)')
    parser.add_argument('--dry-run', action='store_true', help='Preview changes without writing')
    args = parser.parse_args()

    fix_heights(args.map_name, args.tscn_file, args.parent, args.offset, args.dry_run)


if __name__ == '__main__':
    main()
