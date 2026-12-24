"""Copy unmasked, per-layer PSD channels without compositing or decoding RGB."""
from copy import copy

from psd_tools.constants import Compression, Resource, Tag
from psd_tools.psd.image_data import ImageData
from psd_tools.psd.layer_and_mask import (
    ChannelDataList, ChannelImageData, LayerInfo, LayerRecord, LayerRecords,
)
from psd_tools.psd.tagged_blocks import TaggedBlocks


def write_sources(source, layers, path):
    """The sidecar is read as a composition only. The original owns smart objects."""
    document = copy(source._record)
    if document.header.version != 1:
        raise ValueError("PSB source")
    records, channels = LayerRecords(), ChannelImageData()
    for node in layers:
        info, data = [], ChannelDataList()
        for meta, channel in zip(node._record.channel_info, node._channels, strict=True):
            if -1 <= meta.id <= 2:
                info.append(copy(meta))
                data.append(channel)
        if sorted(int(v.id) for v in info) != [-1, 0, 1, 2]:
            raise ValueError("incomplete RGBA channels")
        record = LayerRecord(top=node.top, left=node.left, bottom=node.bottom, right=node.right,
                             name=f"PSP_{node.layer_id}", channel_info=info)
        record.tagged_blocks[Tag.LAYER_ID] = node._record.tagged_blocks[Tag.LAYER_ID]
        records.append(record)
        channels.append(data)
    # No thumbnail, stale merged image, linked-object payload or layer comps.
    document.image_resources = type(document.image_resources)({
        k: v for k, v in document.image_resources.items()
        if k in (Resource.ICC_PROFILE, Resource.ICC_UNTAGGED_PROFILE, Resource.RESOLUTION_INFO)
    })
    info = document.layer_and_mask_information = copy(document.layer_and_mask_information)
    info.tagged_blocks = TaggedBlocks()
    info.global_layer_mask_info = None
    info.layer_info = LayerInfo(len(records), records, channels)
    document.image_data = ImageData.new(document.header, compression=Compression.RLE)
    with path.open("xb") as stream:
        document.write(stream)
