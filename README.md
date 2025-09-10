# Slideshow MP4 Generator

A simple Python script to create long MP4 slideshows from hundreds of images — ideal for memorials, events, or any image collection.  
Supports randomized order, per-image duration, and smooth transitions (crossfade or fade-to-black).

## Features
- Randomizes images from a folder
- User-defined per-image display time (default 5s)
- Transitions:
  - Crossfade/dissolve
  - Fade to black
  - Hard cut (none)
- Handles different aspect ratios (fit or crop)
- Outputs MP4 with H.264 encoding, ready for playback/sharing

## Requirements
- Python 3.9+
- [FFmpeg](https://ffmpeg.org/) installed and on your PATH
- Dependencies:
  ```bash
  pip install moviepy
