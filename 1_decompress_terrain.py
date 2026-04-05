"""
Step 1: Decompress a Godot terrain .scn file (RSCC format) to raw binary.

Usage:
    python 1_decompress_terrain.py <map_name>

Example:
    python 1_decompress_terrain.py Capstone
    python 1_decompress_terrain.py Badlands
    python 1_decompress_terrain.py Granite_MainStreet_Portal

This finds the imported .scn terrain cache in GodotProject/.godot/imported/
and decompresses it to: output/<map_name>_terrain_decompressed.bin
"""
import struct, os, sys, glob

try:
    import zstandard
except ImportError:
    print("ERROR: Install zstandard first:  pip install zstandard")
    sys.exit(1)

# --- Config ---
GODOT_IMPORTED = os.path.join(
    os.path.dirname(__file__), '..', '..', 'GodotProject', '.godot', 'imported'
)
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), 'output')


def find_terrain_scn(map_name):
    """Find the imported terrain .scn file for a given map name."""
    pattern = os.path.join(GODOT_IMPORTED, f'MP_{map_name}_Terrain.glb-*.scn')
    matches = glob.glob(pattern)
    if matches:
        return matches[0]
    
    # Try without MP_ prefix
    pattern = os.path.join(GODOT_IMPORTED, f'{map_name}_Terrain.glb-*.scn')
    matches = glob.glob(pattern)
    if matches:
        return matches[0]
    
    # List available terrain files
    all_terrain = glob.glob(os.path.join(GODOT_IMPORTED, '*Terrain*.scn'))
    print(f"Could not find terrain for '{map_name}'.")
    print(f"\nAvailable terrain files:")
    for f in sorted(all_terrain):
        name = os.path.basename(f).split('.glb-')[0]
        print(f"  {name}")
    return None


def decompress_rscc(path):
    """Decompress a Godot RSCC (zstandard block-compressed) file."""
    with open(path, 'rb') as f:
        magic = f.read(4)
        if magic != b'RSCC':
            print(f"ERROR: Not an RSCC file (magic={magic})")
            return None
        
        comp_mode = struct.unpack('<I', f.read(4))[0]
        block_size = struct.unpack('<I', f.read(4))[0]
        decomp_size = struct.unpack('<I', f.read(4))[0]
        
        print(f"  Compression mode: {comp_mode}")
        print(f"  Block size: {block_size:,}")
        print(f"  Decompressed size: {decomp_size:,} bytes")
        
        # Read block count and compressed sizes
        block_count = (decomp_size // block_size) + 1
        csizes = []
        for _ in range(block_count):
            cs_bytes = f.read(4)
            if len(cs_bytes) < 4:
                break
            csizes.append(struct.unpack('<I', cs_bytes)[0])
        
        print(f"  Blocks: {len(csizes)}")
        
        dctx = zstandard.ZstdDecompressor()
        result = bytearray()
        
        for i, cs in enumerate(csizes):
            cdata = f.read(cs)
            if len(cdata) < cs:
                break
            try:
                decompressed = dctx.decompress(cdata, max_output_size=block_size)
                result.extend(decompressed)
            except Exception:
                result.extend(cdata)  # Uncompressed block
        
        print(f"  Result: {len(result):,} bytes")
        return bytes(result)


def main():
    if len(sys.argv) < 2:
        print("Usage: python 1_decompress_terrain.py <map_name>")
        print("\nExamples:")
        print("  python 1_decompress_terrain.py Capstone")
        print("  python 1_decompress_terrain.py Badlands")
        print("  python 1_decompress_terrain.py Eastwood")
        print("  python 1_decompress_terrain.py Granite_MainStreet_Portal")
        sys.exit(1)
    
    map_name = sys.argv[1]
    
    # Find the terrain file
    scn_path = find_terrain_scn(map_name)
    if not scn_path:
        sys.exit(1)
    
    print(f"\n=== Decompressing terrain for {map_name} ===")
    print(f"  Source: {os.path.basename(scn_path)}")
    
    # Decompress
    data = decompress_rscc(scn_path)
    if data is None:
        sys.exit(1)
    
    # Save
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, f'{map_name}_terrain_decompressed.bin')
    with open(out_path, 'wb') as f:
        f.write(data)
    
    print(f"\n  Saved: {out_path}")
    print(f"  Size: {len(data):,} bytes")
    print(f"\nNext step: python 2_probe_terrain.py {map_name}")


if __name__ == '__main__':
    main()
