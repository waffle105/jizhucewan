"""One-time conversion of the author's published pickle to a CPU checkpoint."""
import io
import pickle
import hashlib
from pathlib import Path
import torch

class CPUUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if module == 'torch.storage' and name == '_load_from_bytes':
            return lambda data: torch.load(io.BytesIO(data), map_location='cpu', weights_only=False)
        return super().find_class(module, name)

if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    source = root / 'models/best_corner.bin'
    with source.open('rb') as f:
        state, centers, corners = CPUUnpickler(f).load()
    torch.save({'state_dict': state, 'mean_centers': torch.as_tensor(centers),
                'mean_corners': torch.as_tensor(corners)}, root / 'models/routernet_cpu.pt')
    print('Source SHA256:', hashlib.sha256(source.read_bytes()).hexdigest())
    print('Mean centers:', centers.tolist())
    print('State entries:', len(state))
