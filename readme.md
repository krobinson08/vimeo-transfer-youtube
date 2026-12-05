# Vimeo to Youtube

## Run over SSH

### Tmux

```bash
tmux new -s vimeo
python3 vimeo_downloader.py
```
Detach: CTL+B then D
Reattach: `tmux attach -t vimeo`

### nohup

```bash
nohup python3 -u download_vimeo_videos.py > ./downloads/download.log 2>&1 &
```

View Progress:
```bash
tail -f ./downloads/download.log
```

## Requirements

```
pip install PyVimeo requests python-dotenv tqdm
```

## Vimeo API

Create an API in vimeo and generate a `.env` file based on the provided example.

### Vimeo Permissions

- public, private, video Files