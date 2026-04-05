"""
Step 2: Probe the decompressed terrain binary to find AABB and vertex data.

Usage:
    python 2_probe_terrain.py <map_name>

Example:
    python 2_probe_terrain.py Capstone

This scans the decompressed binary for:
  - AABB (bounding box): origin position + size
  - vertex_data: offset, length, stride
  - Validates by extracting vertices and checking range

Outputs a config JSON: output/<map_name>_terrain_config.json
"""
import struct, os, sys, json
import numpy as np

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), 'output')


def scan_for_string(data, search_bytes):
    """Find all occurrences of a byte string."""
    positions = []
    start = 0
    while True:
        pos = data.find(search_bytes, start)
        if pos == -1:
            break
        positions.append(pos)
        start = pos + 1
    return positions


def read_float3(data, offset):
    """Read 3 floats at offset."""
    return struct.unpack_from('<3f', data, offset)


def try_extract_vertices(data, vd_start, stride, aabb_pos, aabb_size, max_bytes=None):
    """Try extracting vertices with given parameters. Returns positions array or None."""
    if max_bytes is None:
        max_bytes = len(data) - vd_start
    
    n_verts = max_bytes // stride
    if n_verts < 100:
        return None
    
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
    
    # Validate: terrain should have reasonable ranges
    x_range = positions[:, 0].max() - positions[:, 0].min()
    z_range = positions[:, 2].max() - positions[:, 2].min()
    y_range = positions[:, 1].max() - positions[:, 1].min()
    
    if x_range < 50 or z_range < 50:
        return None
    if y_range > 2000:  # Unreasonably tall
        return None
    
    return positions


def probe_terrain(data, map_name):
    """Scan the binary for AABB and vertex data."""
    print(f"Binary size: {len(data):,} bytes")
    
    # --- Find AABB ---
    # In Godot binary resources, AABB is stored as 6 floats: pos.x, pos.y, pos.z, size.x, size.y, size.z
    # It appears near `aabb` or `custom_aabb` string markers
    
    aabb_strings = scan_for_string(data, b'custom_aabb')
    if not aabb_strings:
        aabb_strings = scan_for_string(data, b'aabb')
    
    print(f"\nFound 'aabb' markers at: {aabb_strings[:10]}")
    
    # --- Find vertex_data ---
    vd_strings = scan_for_string(data, b'vertex_data')
    print(f"Found 'vertex_data' markers at: {vd_strings[:10]}")
    
    # --- Find vertex_count ---
    vc_strings = scan_for_string(data, b'vertex_count')
    print(f"Found 'vertex_count' markers at: {vc_strings[:10]}")
    
    # Try to extract AABB from each marker position
    aabb_candidates = []
    for pos in aabb_strings:
        # Skip past the string + null terminator + possible type marker
        for skip in range(8, 40, 4):
            off = pos + skip
            if off + 24 > len(data):
                continue
            vals = struct.unpack_from('<6f', data, off)
            px, py, pz, sx, sy, sz = vals
            # Terrain AABB should have size > 100m in X and Z
            if 50 < sx < 10000 and 5 < sy < 1000 and 50 < sz < 10000:
                if -5000 < px < 5000 and -500 < py < 5000 and -5000 < pz < 5000:
                    aabb_candidates.append({
                        'marker_offset': pos,
                        'data_offset': off,
                        'pos': (round(px, 2), round(py, 2), round(pz, 2)),
                        'size': (round(sx, 2), round(sy, 2), round(sz, 2)),
                    })
    
    print(f"\nAABB candidates: {len(aabb_candidates)}")
    for c in aabb_candidates[:5]:
        print(f"  offset={c['data_offset']} pos={c['pos']} size={c['size']}")
    
    # Try to extract vertex data info
    vd_candidates = []
    for pos in vd_strings:
        # After 'vertex_data\0', look for type + length
        for skip in range(11, 30):
            off = pos + skip
            if off + 8 > len(data):
                continue
            vtype = struct.unpack_from('<I', data, off)[0]
            vlen = struct.unpack_from('<I', data, off + 4)[0]
            # vertex_data length should be large (> 10KB) and reasonable (< 100MB)
            if 10000 < vlen < 100_000_000:
                vd_candidates.append({
                    'marker_offset': pos,
                    'data_offset': off + 8,
                    'type': vtype,
                    'length': vlen,
                })
    
    print(f"\nVertex data candidates: {len(vd_candidates)}")
    for c in vd_candidates[:5]:
        print(f"  offset={c['data_offset']} type={c['type']} length={c['length']:,}")
    
    # Try to find vertex_count values
    vc_values = []
    for pos in vc_strings:
        for skip in range(12, 28):
            off = pos + skip
            if off + 4 > len(data):
                continue
            val = struct.unpack_from('<I', data, off)[0]
            if 1000 < val < 10_000_000:
                vc_values.append({'offset': off, 'count': val})
    
    print(f"\nVertex count candidates: {len(vc_values)}")
    for c in vc_values[:5]:
        print(f"  offset={c['offset']} count={c['count']:,}")
    
    # --- Try all combinations ---
    print(f"\n=== Testing AABB + vertex_data combinations ===")
    
    best = None
    best_score = 0
    
    for aabb in aabb_candidates:
        aabb_pos = np.array(aabb['pos'])
        aabb_size = np.array(aabb['size'])
        
        for vd in vd_candidates:
            for stride in [8, 12, 16, 24]:
                verts = try_extract_vertices(
                    data, vd['data_offset'], stride, aabb_pos, aabb_size, vd['length']
                )
                if verts is None:
                    continue
                
                x_range = verts[:, 0].max() - verts[:, 0].min()
                z_range = verts[:, 2].max() - verts[:, 2].min()
                score = len(verts) * (x_range * z_range)
                
                if score > best_score:
                    best_score = score
                    best = {
                        'aabb_pos': aabb['pos'],
                        'aabb_size': aabb['size'],
                        'vd_start': vd['data_offset'],
                        'vd_length': vd['length'],
                        'stride': stride,
                        'vertex_count': len(verts),
                        'x_range': (round(float(verts[:, 0].min()), 1), round(float(verts[:, 0].max()), 1)),
                        'y_range': (round(float(verts[:, 1].min()), 1), round(float(verts[:, 1].max()), 1)),
                        'z_range': (round(float(verts[:, 2].min()), 1), round(float(verts[:, 2].max()), 1)),
                    }
    
    if best is None:
        print("\nERROR: Could not find valid terrain vertex data.")
        print("You may need to manually inspect the binary.")
        return None
    
    print(f"\n=== BEST MATCH ===")
    print(f"  AABB pos:      {best['aabb_pos']}")
    print(f"  AABB size:     {best['aabb_size']}")
    print(f"  VD start:      {best['vd_start']}")
    print(f"  VD length:     {best['vd_length']:,}")
    print(f"  Stride:        {best['stride']}")
    print(f"  Vertex count:  {best['vertex_count']:,}")
    print(f"  X range:       {best['x_range']}")
    print(f"  Y range:       {best['y_range']}")
    print(f"  Z range:       {best['z_range']}")
    
    # Save config
    config = {
        'map_name': map_name,
        'aabb_pos': list(best['aabb_pos']),
        'aabb_size': list(best['aabb_size']),
        'vd_start': best['vd_start'],
        'vd_length': best['vd_length'],
        'stride': best['stride'],
        'vertex_count': best['vertex_count'],
        'x_range': list(best['x_range']),
        'y_range': list(best['y_range']),
        'z_range': list(best['z_range']),
    }
    
    config_path = os.path.join(OUTPUT_DIR, f'{map_name}_terrain_config.json')
    with open(config_path, 'w') as f:
        json.dump(config, f, indent=2)
    
    print(f"\n  Config saved: {config_path}")
    print(f"\nNext step: python 3_terrain_height.py {map_name} <x> <z>")
    print(f"  Example: python 3_terrain_height.py {map_name} 100 -200")
    
    return config


def main():
    if len(sys.argv) < 2:
        print("Usage: python 2_probe_terrain.py <map_name>")
        sys.exit(1)
    
    map_name = sys.argv[1]
    bin_path = os.path.join(OUTPUT_DIR, f'{map_name}_terrain_decompressed.bin')
    
    if not os.path.exists(bin_path):
        print(f"ERROR: {bin_path} not found.")
        print(f"Run step 1 first: python 1_decompress_terrain.py {map_name}")
        sys.exit(1)
    
    print(f"=== Probing terrain for {map_name} ===")
    with open(bin_path, 'rb') as f:
        data = f.read()
    
    probe_terrain(data, map_name)


if __name__ == '__main__':
    main()
