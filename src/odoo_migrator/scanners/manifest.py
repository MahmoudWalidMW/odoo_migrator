from .models import Observation, SourceSpan, normalized

class ManifestScanner:
    @staticmethod
    def scan(parsed, module, file="__manifest__.py", scope="runtime"):
        data = getattr(parsed, "data", parsed)
        if not isinstance(data, dict): return []
        observations=[]
        for key in ("version","depends","data","demo","assets","installable","external_dependencies","license"):
            if key in data: observations.append(Observation("MANIFEST_"+key.upper(),module,file,scope,{"value":data[key]},SourceSpan(1),scanner="manifest"))
        return normalized(observations)
