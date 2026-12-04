- [] Connect to person for info: AI tool
- [] Discriminate average price and cut on lower


### Telegram topics
Adding the bot as admin is almost enough — three specifics:
The group must be a supergroup with Topics enabled (group Settings → Topics). Plain groups have no topics; switching Topics on converts it.
The bot needs the Manage Topics admin toggle specifically — createForumTopic states: "the bot must be an administrator in the chat for this to work and must have the can_manage_topics administrator right" (Bot API, createForumTopic).
I do need one thing from you: the chat id (a number like -1001234567890). I can't discover it. Since an admin bot receives all group messages ("bot admins always receive all messages", Bot Features → Privacy mode), just post anything in the group and run:
curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/getUpdates" | python3 -m json.tool | grep -A3 '"chat"'
