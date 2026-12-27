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
