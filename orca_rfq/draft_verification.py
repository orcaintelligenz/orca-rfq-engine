"""Fail-closed checks for the Outlook draft before a send action.

Prototype only; the protected relay must fetch the body as text and separately
list attachments, including inline attachments, before calling this check.
"""


def verified_draft(message, attachments, expected):
    if not isinstance(message,dict) or not isinstance(attachments,list) or not isinstance(expected,dict):return False
    if message.get('isDraft') is not True or attachments:return False
    if message.get('hasAttachments') is not False:return False
    if message.get('ccRecipients') or message.get('bccRecipients') or message.get('replyTo'):return False
    recipients=message.get('toRecipients')
    if not isinstance(recipients,list) or len(recipients)!=1:return False
    entry=recipients[0]
    if not isinstance(entry,dict) or not isinstance(entry.get('emailAddress'),dict):return False
    address=entry['emailAddress'].get('address')
    if not isinstance(address,str) or address.strip().casefold()!=str(expected.get('recipient','')).strip().casefold():return False
    if message.get('subject')!=expected.get('subject'):return False
    body=message.get('body')
    if not isinstance(body,dict) or str(body.get('contentType','')).casefold()!='text':return False
    content=body.get('content');target=expected.get('body')
    if not isinstance(content,str) or not isinstance(target,str):return False
    return content.replace('\r\n','\n')==target.replace('\r\n','\n')

