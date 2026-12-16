// Google Apps Script "mail relay": lets the pilot send its daily report over HTTPS
// (Render's free plan blocks normal SMTP). It sends FROM the Google account that owns this script.
// 1) Change TOKEN below to a long random string (same value goes into Render as MAIL_WEBHOOK_TOKEN).
// 2) Deploy > New deployment > Web app > Execute as: Me > Who has access: Anyone > Deploy. Copy the /exec URL.
var TOKEN = "CHANGE-ME-TO-A-LONG-RANDOM-STRING";
var ALLOWED_TO = ["squad_1@pg27.mesaschool.co"];  // the relay can only mail these addresses

function doPost(e) {
  var d = JSON.parse(e.postData.contents);
  if (d.token !== TOKEN) return ContentService.createTextOutput("forbidden");
  if (ALLOWED_TO.indexOf(String(d.to).toLowerCase()) < 0) return ContentService.createTextOutput("recipient not allowed");
  GmailApp.sendEmail(d.to, d.subject, d.body);
  return ContentService.createTextOutput("ok");
}
