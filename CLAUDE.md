# Project notes

- Background music: always use `music/bg_music.mp3` ("In this town") as the background music for every voiceover/animation.
- Mix it under the voice at ~15% volume, trimmed to the voiceover length plus a ~2s fade-out. Output: `voiceover_with_music.mp3`.
- Animation: `python3 animate.py` renders a 3D Roblox-style short in Blender (pip install bpy faster-whisper) -> `animation.mp4`, timed with word timestamps in `timings.json`. `python3 animate.py preview` renders one still per shot.
