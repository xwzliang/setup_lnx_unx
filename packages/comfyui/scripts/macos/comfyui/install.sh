"$SETUP_PYTHON" -c '
import sys
if sys.version_info < (3, 10):
    sys.exit("ComfyUI requires Python 3.10 or newer. Activate a compatible virtual environment and rerun ./setup.")
'

xcode-select --install

"$SETUP_PYTHON" -m pip install --pre torch torchvision torchaudio --extra-index-url https://download.pytorch.org/whl/nightly/cpu

"$SETUP_PYTHON" verify.py

mkdir -p "$HOME/git/Downloads"
cd "$HOME/git/Downloads"
git clone https://github.com/comfyanonymous/ComfyUI.git

cd ComfyUI

"$SETUP_PYTHON" -m pip install -r requirements.txt

cd custom_nodes
git clone https://github.com/ltdrdata/ComfyUI-Manager.git

# cd ..
# PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0 python3 main.py --listen 0.0.0.0
# --use-split-cross-attention
