"""Computer Vision engine (detection, ByteTrack, team classification, heatmaps, worker).

NOTE: ``torch`` and ``ultralytics`` are NEVER imported at module level here so the FastAPI
API process stays lightweight and holds zero CUDA context.
"""
