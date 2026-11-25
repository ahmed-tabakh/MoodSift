from fastembed import ImageEmbedding, TextEmbedding

image_models = {item["model"] for item in ImageEmbedding.list_supported_models()}
text_models = {item["model"] for item in TextEmbedding.list_supported_models()}
print("Qdrant/clip-ViT-B-32-vision" in image_models)
print("Qdrant/clip-ViT-B-32-text" in text_models)
print(sorted(model for model in text_models if "clip" in model.lower()))
