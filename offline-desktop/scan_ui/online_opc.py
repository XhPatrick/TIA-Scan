import asyncio
from datetime import datetime
from ipaddress import ip_address
from urllib.parse import urlsplit

from .i18n import tr
from .online_addresses import node_identity


def opc_endpoint(text):
    endpoint = text.strip()
    if "://" not in endpoint:
        try:
            ip = ip_address(endpoint)
        except ValueError:
            raise ValueError(tr("请输入 IP 地址或含主机和端口的 opc.tcp:// 地址。")) from None
        host = f"[{ip}]" if ip.version == 6 else str(ip)
        return f"opc.tcp://{host}:4840"
    address = urlsplit(endpoint)
    if address.scheme != "opc.tcp" or not address.hostname or not address.port:
        raise ValueError(tr("请输入 IP 地址或含主机和端口的 opc.tcp:// 地址。"))
    if address.username is not None:
        raise ValueError(tr("请在认证字段中输入凭据。"))
    return endpoint


def read_opc(endpoint, node_id, **security):
    value, = _read_nodes(endpoint, [node_id], stopped=None, **security)
    if isinstance(value, Exception):
        raise value
    return value


def read_opc_batch(endpoint, targets, *, stopped, namespace_uris=None, **security):
    """For monitoring, pass one URI slot per target. Successful reads bind empty slots."""
    if not targets or stopped():
        return []
    values = _read_nodes(endpoint, [target for target, _kind in targets], stopped=stopped,
                         namespace_uris=namespace_uris, **security)
    return [(False, str(value) or type(value).__name__) if isinstance(value, Exception) else (True, value)
            for value in values]


def _read_nodes(endpoint, node_ids, stopped, *, namespace_uris=None, username="", password="",
                certificate="", private_key="", server_certificate=""):
    endpoint = opc_endpoint(endpoint)
    files = (certificate, private_key, server_certificate)
    if any(files) and not all(files):
        raise ValueError(tr("请选择客户端证书、私钥和受信任的服务器证书。"))
    if (username or password) and not all(files):
        raise ValueError(tr("用户名认证需要签名并加密的连接。"))
    if password and not username:
        raise ValueError(tr("请输入用户名。"))
    try:
        return asyncio.run(_read(endpoint, node_ids, stopped, namespace_uris, username, password, *files))
    except ModuleNotFoundError as exc:
        raise RuntimeError(tr("OPC UA 依赖未安装，请安装 offline-desktop/requirements.txt。")) from exc
    except TimeoutError as exc:
        raise TimeoutError(tr("OPC UA 请求超时。")) from exc


async def _read_attributes(client, nodes, stopped):
    from asyncua.ua.uaerrors import BadTooManyOperations

    data = []
    offset = 0
    batch_size = len(nodes)
    while offset < len(nodes):
        if stopped and stopped():
            return None
        chunk = nodes[offset:offset + batch_size]
        try:
            data.extend(await client.read_attributes(chunk))
        except BadTooManyOperations:
            if len(chunk) == 1:
                raise
            batch_size = len(chunk) // 2
            continue
        offset += len(chunk)
    return data


def _session_nodes(client, targets, namespace_uris, table, values):
    from asyncua import ua

    nodes, positions = [], []
    for i, target in targets:
        if namespace_uris is not None:
            index = target.NamespaceIndex
            uri = namespace_uris[i]
            if uri is None and index < len(table):
                uri = table[index]
            if not uri or table.count(uri) != 1:
                values[i] = ValueError(tr("OPC UA 命名空间不可用：{uri}", uri=uri or f"ns={index}"))
                continue
            target = ua.NodeId(target.Identifier, table.index(uri))
        nodes.append(client.get_node(target))
        positions.append(i)
    return nodes, positions


async def _read(endpoint, node_ids, stopped, namespace_uris, username, password,
                certificate, private_key, server_certificate):
    from asyncua import Client, ua
    from asyncua.crypto import uacrypto
    from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256
    from cryptography import x509

    client = Client(endpoint, timeout=4)
    targets = []
    values = [None] * len(node_ids)
    for i, node_id in enumerate(node_ids):
        try:
            if node_id is None:
                target = ua.NodeId(ua.ObjectIds.Server_ServerStatus_State)
            else:
                # Reuse the editor's typed identifier. Re-parsing text can turn Base64 starting with 0x into hex.
                identity = node_identity(node_id)
                if identity is None:
                    raise ValueError(tr("请输入使用命名空间索引的 NodeId，例如 ns=2;s=Temperature。"))
                namespace, _, identifier = identity
                target = ua.NodeId(identifier, namespace)
            targets.append((i, target))
        except (ValueError, ua.UaError) as exc:
            values[i] = exc
    if not targets:
        return values
    if stopped and stopped():
        return []
    try:
        async with asyncio.timeout(12):
            if certificate:
                cert = await uacrypto.load_certificate(certificate)
                names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                uris = names.get_values_for_type(x509.UniformResourceIdentifier)
                if not uris:
                    raise ValueError(tr("客户端证书缺少应用程序 URI。"))
                client.application_uri = uris[0]
                await client.set_security(SecurityPolicyBasic256Sha256, uacrypto.der_from_x509(cert),
                                          private_key, server_certificate=server_certificate)
            if username:
                client.set_user(username)
                client.set_password(password)
            async with client:
                # An index is valid only in the session that supplied the namespace table.
                table = await client.get_namespace_array() if namespace_uris is not None else None
                nodes, positions = _session_nodes(client, targets, namespace_uris, table, values)
                data = await _read_attributes(client, nodes, stopped)
                if data is None:
                    return []
                for i, node, result in zip(positions, nodes, data, strict=True):
                    try:
                        result.StatusCode.check()
                        value = result.Value.Value if result.Value is not None else None
                        if node_ids[i] is None:
                            values[i] = ua.ServerState(value).name
                        elif isinstance(value, datetime):
                            values[i] = value.isoformat()
                        else:
                            values[i] = "Null" if value is None else str(value)
                        if namespace_uris is not None:
                            namespace_uris[i] = table[node.nodeid.NamespaceIndex]
                    except (ua.UaStatusCodeError, ValueError) as exc:
                        values[i] = exc
                return values
    finally:
        client.disconnect_socket()
