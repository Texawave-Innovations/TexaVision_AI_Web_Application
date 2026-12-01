from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from pathlib import Path
out=Path('output');out.mkdir(exist_ok=True)
doc=Document();s=doc.sections[0];s.top_margin=s.bottom_margin=Inches(.7);s.left_margin=s.right_margin=Inches(.8)
s.page_width=Inches(8.27);s.page_height=Inches(11.69)
for name in ['Normal','Title','Subtitle','Heading 1','Heading 2']:
 st=doc.styles[name];st.font.name='Calibri';st.font.color.rgb=RGBColor(0,0,0)
doc.styles['Normal'].font.size=Pt(11)
doc.styles['Normal'].paragraph_format.space_after=Pt(7)
doc.styles['Title'].font.size=Pt(25)
doc.styles['Heading 1'].font.size=Pt(15)
doc.styles['Heading 1'].paragraph_format.space_before=Pt(14)
doc.add_paragraph('Camera Integration Requirements for ERP','Title')
doc.add_paragraph('Implementation brief  |  23 September 2026')
doc.add_paragraph('This document explains what is needed to display camera video inside the ERP, using the existing Camera Live viewer as a starting point. The next step is to integrate the verified working feed, then add other cameras after their individual connections are confirmed.')
doc.add_heading('Current camera status',1)
t=doc.add_table(rows=1,cols=3);t.autofit=False
widths=[1.45,1.25,3.95]
for c,w,txt in zip(t.rows[0].cells,widths,['Camera','Local address','Last verified result']):c.width=Inches(w);c.text=txt
for data in [('Mech Room','<camera-ip>','Live video verified in Camera Live at 640 by 360 pixels with updating frames.'),('ElectricalRoom','<camera-ip>','Reachable, but the latest diagnostic rejected the supplied saved credential at login. Live video remains unverified.')]:
 for c,w,txt in zip(t.add_row().cells,widths,data):c.width=Inches(w);c.text=txt
for i,row in enumerate(t.rows):
 for c in row.cells:
  pr=c._tc.get_or_add_tcPr();shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'E8EEF3' if i==0 else 'FFFFFF');pr.append(shade)
  borders=OxmlElement('w:tcBorders')
  for side in ['top','left','bottom','right']:
   b=OxmlElement('w:'+side);b.set(qn('w:val'),'single');b.set(qn('w:sz'),'4');b.set(qn('w:color'),'D9D9D9');borders.append(b)
  pr.append(borders)
  margins=OxmlElement('w:tcMar')
  for side in ['top','left','bottom','right']:
   e=OxmlElement('w:'+side);e.set(qn('w:w'),'100');e.set(qn('w:type'),'dxa');margins.append(e)
  pr.append(margins)
  for p in c.paragraphs:
   p.paragraph_format.space_after=Pt(3)
   for r in p.runs:r.font.size=Pt(10);r.bold=(i==0)
doc.add_paragraph('These are results from the project tests, not a continuous availability guarantee. The ElectricalRoom results do not establish a hardware fault.')
doc.add_heading('Required components',1)
for title,body in [
('Camera access','Each camera needs a confirmed local IP address, device username and password, supported video protocol, port, channel and stream. Reserve its address in the router to avoid unexpected changes.'),
('Local connector','An always-on computer on the camera network runs the connector and video decoder. The existing project uses Python and FFmpeg to convert camera video into JPEG frames for browser display.'),
('ERP camera page','Provide camera names, live viewing, connection status and start or stop controls. Audio, recording, playback and pan or tilt control require separate implementation and validation.'),
('Access controls','Use ERP permissions to decide who can view each camera. Keep credentials on the server, protect browser traffic with HTTPS, and authorize every video and control request.')]:
 p=doc.add_paragraph();p.add_run(title+'. ').bold=True;p.add_run(body)
doc.add_page_break()
doc.add_heading('Connection design',1)
doc.add_paragraph('Camera → local connector → authenticated ERP video endpoint → ERP camera page')
doc.add_paragraph('The address http://127.0.0.1:8765/ refers to the computer that opens it. It is suitable for the current local demonstration, but it is not a shared address that remote ERP users can use to reach this PC.')
doc.add_paragraph('For an ERP hosted in the office, deploy the connector on a reliable local server and provide an authenticated route through the ERP. For a cloud ERP or viewing from outside the office, establish a secure private connection or authenticated outbound relay between the office connector and the ERP infrastructure. Do not expose camera ports directly to the internet.')
doc.add_paragraph('The current viewer is a prototype. Production integration needs ERP authentication, protected credential storage, automatic service startup, connection recovery and operational logging. Simply embedding the local address is not a complete integration.')
doc.add_heading('Information needed from the ERP team',1)
for text in [
'ERP project folder or repository, frontend and backend technologies, and deployment environment.',
'Whether viewing is required only in the office or also remotely, and the ERP domain if deployed.',
'Camera list with names, local addresses, models and supported access methods. Supply credentials through a secure setup process, not in this document.',
'Expected number of cameras and simultaneous viewers, acceptable delay and desired video quality.',
'User roles allowed to view or control cameras, and whether audio, recording or playback is required.']:
 doc.add_paragraph(text,'List Bullet')
doc.add_heading('Implementation and acceptance',1)
for text in [
'Confirm the working camera feed and resolve ElectricalRoom authentication before adding its live view.',
'Connect the local service to the ERP and implement a camera page with permission checks.',
'Configure secure deployment, automatic startup, reconnection and clear offline messages.',
'Verify moving video, correct camera labels, authorized access, blocked unauthorized access and recovery after a network interruption.',
'Test expected viewer load and confirm that passwords are absent from frontend code, URLs and logs.']:
 doc.add_paragraph(text,'List Number')
doc.core_properties.title='Camera Integration Requirements for ERP'
doc.core_properties.subject='Requirements and deployment plan for ERP camera viewing'
doc.save(out/'Camera_ERP_Integration_Requirements.docx')
print(str((out/'Camera_ERP_Integration_Requirements.docx').resolve()))
