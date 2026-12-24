# Sentence embeddings

`minishlab/potion-base-8M` by Minish Lab, MIT licensed, truncated to 128
dimensions and quantised to int8. Used by `services/precedents.py`.

    from model2vec import StaticModel
    StaticModel.from_pretrained("minishlab/potion-base-8M", quantize_to="int8", dimensionality=128)
