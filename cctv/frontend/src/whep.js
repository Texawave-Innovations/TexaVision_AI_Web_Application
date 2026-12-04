// Minimal WHEP (WebRTC-HTTP Egress Protocol) client for MediaMTX.
export async function startWhep(url, videoEl, onState, token) {
  const pc = new RTCPeerConnection({ iceServers: [] })
  pc.addTransceiver('video', { direction: 'recvonly' })
  pc.addTransceiver('audio', { direction: 'recvonly' })
  pc.ontrack = (e) => { if (videoEl.srcObject !== e.streams[0]) videoEl.srcObject = e.streams[0] }
  pc.onconnectionstatechange = () => onState?.(pc.connectionState)

  const offer = await pc.createOffer()
  await pc.setLocalDescription(offer)
  await new Promise((resolve) => {            // wait for ICE gathering so the offer carries candidates
    if (pc.iceGatheringState === 'complete') return resolve()
    const t = setTimeout(resolve, 1500)
    pc.onicegatheringstatechange = () => { if (pc.iceGatheringState === 'complete') { clearTimeout(t); resolve() } }
  })
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/sdp', ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: pc.localDescription.sdp })
  if (!res.ok) { pc.close(); throw new Error(`WHEP ${res.status}`) }
  await pc.setRemoteDescription({ type: 'answer', sdp: await res.text() })
  return pc
}
