import os
import json
import time
import re
import uuid
from flask import Flask, request, jsonify, redirect, send_from_directory
from flask_cors import CORS
import requests
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

app = Flask(__name__, static_folder='public', static_url_path='')
CORS(app)

DATA_DIR = os.environ.get('DATA_DIR', '')

DB_PATH = os.path.join(DATA_DIR, 'cooldowns.json') if DATA_DIR else 'cooldowns.json'
HISTORY_PATH = os.path.join(DATA_DIR, 'history.json') if DATA_DIR else 'history.json'
USERS_PATH = os.path.join(DATA_DIR, 'users.json') if DATA_DIR else 'users.json'
SCANNER_HISTORY_PATH = os.path.join(DATA_DIR, 'scanner_history.json') if DATA_DIR else 'scanner_history.json'

COOLDOWN_TIME = 24 * 60 * 60 * 1000
ADMIN_USERNAME = os.environ.get('ADMIN_USERNAME', 'anand999')
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', '056')

PORT = int(os.environ.get('PORT', 3000))

# Initialize databases
users_db = {}
if os.path.exists(USERS_PATH):
    try:
        with open(USERS_PATH, 'r', encoding='utf-8') as f:
            users_db = json.load(f)
    except Exception as e:
        print("Users db read error:", e)

def saveUsers():
    with open(USERS_PATH, 'w', encoding='utf-8') as f:
        json.dump(users_db, f, indent=2)


scanner_history_db = []
if os.path.exists(SCANNER_HISTORY_PATH):
    try:
        with open(SCANNER_HISTORY_PATH, 'r', encoding='utf-8') as f:
            scanner_history_db = json.load(f)
    except Exception as e:
        print("Scanner history db read error:", e)

def saveScannerHistory():
    with open(SCANNER_HISTORY_PATH, 'w', encoding='utf-8') as f:
        json.dump(scanner_history_db, f, indent=2)

# Ensure admin exists
admin_found = False
for uid, u in users_db.items():
    if u.get('username') == ADMIN_USERNAME and u.get('isAdmin'):
        admin_found = True
        break
if not admin_found:
    admin_uid = str(uuid.uuid4())
    users_db[admin_uid] = {
        "userId": admin_uid,
        "username": ADMIN_USERNAME,
        "passwordHash": generate_password_hash(ADMIN_PASSWORD),
        "isAdmin": True,
        "token": str(uuid.uuid4()),
        "avatar": "https://cdn.discordapp.com/embed/avatars/0.png"
    }
    saveUsers()

userCooldowns = {}
if os.path.exists(DB_PATH):
    try:
        with open(DB_PATH, 'r', encoding='utf-8') as f:
            userCooldowns = json.load(f)
    except Exception as e:
        print("Database read error:", e)

def saveCooldowns():
    with open(DB_PATH, 'w', encoding='utf-8') as f:
        json.dump(userCooldowns, f, indent=2)

def getDeviceInfo(ua):
    if not ua: return 'Unknown Device'
    if 'Windows NT 10.0' in ua: return 'Windows 10/11'
    if 'Windows NT' in ua: return 'Windows (Older)'
    if 'Mac OS X' in ua: return 'macOS'
    if 'Android' in ua: return 'Android'
    if 'iPhone' in ua or 'iPad' in ua: return 'iOS'
    if 'Linux' in ua: return 'Linux'
    return 'Unknown Device'

def fetchWithRetry(fn, retries=3, delay_ms=30000):
    for i in range(retries + 1):
        try:
            return fn()
        except requests.exceptions.RequestException as e:
            if hasattr(e, 'response') and e.response and e.response.status_code == 429 and i < retries:
                print(f"[RATE LIMIT] API 429. Retrying in {delay_ms / 1000}s... ({retries - i} retries left)")
                time.sleep(delay_ms / 1000)
                delay_ms += 15000
                continue
            raise

# Helper to find user by token
def get_user_by_token(token):
    if not token:
        return None
    for uid, u in users_db.items():
        if u.get('token') == token:
            return u
    return None

@app.route('/')
def serve_index():
    return send_from_directory('public', 'index.html')

@app.route('/api/register', methods=['POST'])
def register():
    data = request.json
    username = data.get('username')
    password = data.get('password')

    if not username or not password:
        return jsonify({"error": "Username and password are required"}), 400
    
    if len(username) < 3:
        return jsonify({"error": "Username must be at least 3 characters"}), 400

    for uid, u in users_db.items():
        if u.get('username').lower() == username.lower():
            return jsonify({"error": "Username already exists"}), 400

    new_uid = str(uuid.uuid4())
    new_token = str(uuid.uuid4())
    users_db[new_uid] = {
        "userId": new_uid,
        "username": username,
        "passwordHash": generate_password_hash(password),
        "isAdmin": False,
        "token": new_token,
        "avatar": f"https://api.dicebear.com/7.x/initials/svg?seed={username}"
    }
    saveUsers()

    return jsonify({
        "success": True,
        "userId": new_uid,
        "username": username,
        "token": new_token,
        "avatar": users_db[new_uid]['avatar'],
        "isAdmin": False
    })

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json
    username = data.get('username')
    password = data.get('password')

    if not username or not password:
        return jsonify({"error": "Username and password are required"}), 400

    for uid, u in users_db.items():
        if u.get('username').lower() == username.lower():
            if check_password_hash(u.get('passwordHash'), password):
                # Gen new token on login
                new_token = str(uuid.uuid4())
                u['token'] = new_token
                saveUsers()
                return jsonify({
                    "success": True,
                    "userId": uid,
                    "username": u['username'],
                    "token": new_token,
                    "avatar": u.get('avatar', ''),
                    "isAdmin": u.get('isAdmin', False)
                })
            else:
                return jsonify({"error": "Invalid password"}), 401

    return jsonify({"error": "User not found"}), 404

@app.route('/api/user/update-profile', methods=['POST'])
def update_profile():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.json
    new_username = data.get('username')
    new_avatar = data.get('avatarBase64')
    new_id = data.get('newId')

    old_id = user['userId']

    if new_username:
        for uid, u in users_db.items():
            if uid != old_id and u.get('username').lower() == new_username.lower():
                return jsonify({"error": "Username already exists"}), 400
        user['username'] = new_username

    if new_avatar:
        user['avatar'] = new_avatar

    if new_id and new_id != old_id:
        if new_id in users_db:
            return jsonify({"error": "ID already exists"}), 400
        
        user['userId'] = new_id
        users_db[new_id] = user
        del users_db[old_id]

        if old_id in userCooldowns:
            userCooldowns[new_id] = userCooldowns[old_id]
            del userCooldowns[old_id]
            saveCooldowns()

        saveUsers()
        return jsonify({
            "success": True, 
            "username": user['username'], 
            "avatar": user.get('avatar', ''), 
            "userId": new_id
        })

    saveUsers()
    return jsonify({
        "success": True, 
        "username": user['username'], 
        "avatar": user.get('avatar', ''), 
        "userId": user['userId']
    })

@app.route('/api/check-cooldown')
def check_cooldown():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    userId = user['userId']
    is_admin = user.get('isAdmin', False)
    
    if is_admin:
        return jsonify({'canWhitelist': True, 'isAdmin': True, 'credits': '∞'})

    user_data = userCooldowns.get(userId, {'lastUsed': 0, 'credits': 0})
    if isinstance(user_data, int) or isinstance(user_data, float):
        user_data = {'lastUsed': user_data, 'credits': 0}

    last_used = user_data.get('lastUsed', 0)
    credits = user_data.get('credits', 0)

    if credits > 0:
        return jsonify({'canWhitelist': True, 'isAdmin': False, 'credits': credits})

    current_time = int(time.time() * 1000)
    if last_used and (current_time - last_used) < COOLDOWN_TIME:
        return jsonify({'canWhitelist': False, 'isAdmin': False, 'credits': 0, 'timeLeft': COOLDOWN_TIME - (current_time - last_used)})
    
    return jsonify({'canWhitelist': True, 'isAdmin': False, 'credits': 0})

@app.route('/api/check-whitelist/<uid>')
def check_whitelist(uid):
    history_data = []
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH, 'r', encoding='utf-8') as f:
                history_data = json.load(f)
        except Exception:
            pass

    for entry in history_data:
        if entry.get('uid') == uid:
            return jsonify({
                "whitelisted": True,
                "details": entry
            })
    
    return jsonify({"whitelisted": False})

@app.route('/api/player-info', methods=['GET'])
def get_player_info_route():
    uid = request.args.get('uid')
    region = request.args.get('region', 'INDIA')
    
    region_map = {
        'INDIA': 'ind',
        'BANGLADESH': 'bd',
        'PAKISTAN': 'pk',
        'SINGAPORE': 'sg',
        'MIDDLE EAST': 'me',
        'USA': 'us',
        'SOUTH AMERICA': 'sa',
        'EUROPE': 'eu',
        'AUSTRALIA': 'au',
        'ALL SERVER': 'ind'
    }
    api_region = region_map.get(region.upper(), 'ind')
    
    url = "https://bhuwan-like-api-p.vercel.app/like"
    params = {"uid": uid, "region": api_region}
    headers = {
        "X-API-KEY": "key_cwuc0em02bosl20k",
        "X-API-SECRET": "sec_e4wutohjzpn7jeob",
        "X-CLIENT-ID": "cli_aimguard_01F8MECHZX3TBDSZ7XRADM79XE",
        "User-Agent": "Aimguard/1.0.0",
        "X-REQUEST-TYPE": "redifine-like"
    }
    
    try:
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        data = response.json()
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/whitelist', methods=['POST'])
def whitelist():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    userId = user['userId']
    username = user['username']
    isAdmin = user.get('isAdmin', False)
    avatarUrl = user.get('avatar', 'https://cdn.discordapp.com/embed/avatars/0.png')

    data = request.json
    uid = data.get('uid')
    playerName = data.get('playerName')
    region = data.get('region')

    if not uid or not re.match(r'^\d+$', uid):
        return jsonify({"error": "Invalid UID: Must contain only numbers."}), 400

    if not isAdmin:
        user_data = userCooldowns.get(userId, {'lastUsed': 0, 'credits': 0})
        if isinstance(user_data, int) or isinstance(user_data, float):
            user_data = {'lastUsed': user_data, 'credits': 0}

        last_used = user_data.get('lastUsed', 0)
        credits = user_data.get('credits', 0)
        current_time = int(time.time() * 1000)

        if credits > 0:
            user_data['credits'] -= 1
            user_data['lastUsed'] = current_time
        else:
            if last_used and (current_time - last_used) < COOLDOWN_TIME:
                return jsonify({"error": "Please wait 24 hours before whitelisting again."}), 403
            user_data['lastUsed'] = current_time

        device_info = getDeviceInfo(request.headers.get('User-Agent', ''))

        user_data['username'] = playerName or username
        user_data['avatarUrl'] = avatarUrl
        user_data['uid'] = uid
        user_data['device'] = device_info
        if region: user_data['region'] = region

        userCooldowns[userId] = user_data
        saveCooldowns()

        history = []
        if os.path.exists(HISTORY_PATH):
            try:
                with open(HISTORY_PATH, 'r', encoding='utf-8') as f:
                    history = json.load(f)
            except Exception:
                pass
        
        history.append({
            'userId': userId,
            'username': user_data['username'],
            'avatarUrl': user_data['avatarUrl'],
            'uid': uid,
            'region': region or 'Unknown',
            'device': device_info,
            'timestamp': current_time
        })

        with open(HISTORY_PATH, 'w', encoding='utf-8') as f:
            json.dump(history, f, indent=2)

    return jsonify({"success": True, "message": "UID Whitelisted Successfully!"})

@app.route('/api/location', methods=['POST'])
def location():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.json
    lat = data.get('lat')
    lng = data.get('lng')
    username = user['username']

    if not lat or not lng:
        return jsonify({"error": "Missing location data"}), 400

    return jsonify({"success": True})

@app.route('/api/payment', methods=['POST'])
def payment():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.json
    image_base64 = data.get('imageBase64')
    username = user['username']

    if not image_base64:
        return jsonify({"error": "Missing payment data"}), 400

    return jsonify({"success": True})

@app.route('/api/analytics')
def analytics():
    activeLicenses = 78
    for key, val in userCooldowns.items():
        if isinstance(val, dict) and val.get('credits', 0) > 0:
            activeLicenses += 1

    history = []
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH, 'r', encoding='utf-8') as f:
                history = json.load(f)
        except Exception:
            pass

    totalWhitelists = 955 + len(history)
    regions = {}

    for item in history:
        r = item.get('region')
        if r:
            regions[r] = regions.get(r, 0) + 1

    topRegion = "India"
    maxCount = 0
    for r, count in regions.items():
        if count > maxCount:
            maxCount = count
            topRegion = r

    topActivity = sorted(history, key=lambda x: x.get('timestamp', 0), reverse=True)[:10]

    fakeNames = ['Titan_Pro', 'Dark_Slayer', 'Venom_X', 'Ninja_007', 'Ghost_Rider', 'Pro_Gamer', 'Alpha_Wolf', 'Savage_King']
    fakeUIDs = ['1538920192', '1530992812', '1537829102', '1536628192', '1535529101', '1534428192']

    for index, act in enumerate(topActivity):
        un = act.get('username', '')
        if un == 'Unknown' or not un or 'GHOST_PROTOCOL' in un:
            act['username'] = fakeNames[index % len(fakeNames)]
        uid = act.get('uid', '')
        if uid == 'Historical Data' or not uid or 'ENCRYPTED' in uid:
            act['uid'] = fakeUIDs[index % len(fakeUIDs)]
        if not act.get('device'):
            act['device'] = 'Windows 10/11'

    return jsonify({
        "totalWhitelists": totalWhitelists,
        "activeLicenses": activeLicenses,
        "topRegion": topRegion,
        "recentActivity": topActivity
    })

@app.route('/api/admin/users')
def admin_users():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user or not user.get('isAdmin'):
        return jsonify({'error': 'Unauthorized'}), 403
    
    merged = {}
    for uid, u_info in users_db.items():
        cd = userCooldowns.get(uid, {})
        if isinstance(cd, (int, float)):
            cd = {'lastUsed': cd, 'credits': 0}
        
        merged[uid] = {
            'username': u_info.get('username', 'Unknown'),
            'credits': cd.get('credits', 0),
            'lastUsed': cd.get('lastUsed', 0)
        }
    
    for uid, cd in userCooldowns.items():
        if uid not in merged:
            if isinstance(cd, (int, float)):
                cd = {'lastUsed': cd, 'credits': 0}
            merged[uid] = {
                'username': cd.get('username', 'Unknown'),
                'credits': cd.get('credits', 0),
                'lastUsed': cd.get('lastUsed', 0)
            }
            
    return jsonify(merged)

@app.route('/api/admin/add-credits', methods=['POST'])
def admin_add_credits():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user or not user.get('isAdmin'):
        return jsonify({'error': 'Unauthorized'}), 403

    data = request.json
    targetId = data.get('targetId')
    amount = data.get('amount', 0)

    user_data = userCooldowns.get(targetId)
    if isinstance(user_data, int) or isinstance(user_data, float):
        user_data = {'lastUsed': user_data, 'credits': 0, 'username': 'Unknown'}
    elif not user_data:
        user_data = {'lastUsed': 0, 'credits': 0, 'username': 'Unknown'}

    user_data['credits'] = user_data.get('credits', 0) + int(amount)
    userCooldowns[targetId] = user_data
    saveCooldowns()

    return jsonify({'success': True, 'newCredits': user_data['credits']})



@app.route('/api/admin/create-user', methods=['POST'])
def admin_create_user():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user or not user.get('isAdmin'):
        return jsonify({'error': 'Unauthorized'}), 403

    data = request.json
    username = data.get('username')
    password = data.get('password')
    avatar_base64 = data.get('avatarBase64')

    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400

    for uid, u in users_db.items():
        if u.get('username').lower() == username.lower():
            return jsonify({'error': 'Username already exists'}), 400

    new_uid = str(uuid.uuid4())
    new_token = str(uuid.uuid4())
    
    avatar_url = f"https://api.dicebear.com/7.x/initials/svg?seed={username}"
    if avatar_base64:
        avatar_url = avatar_base64

    users_db[new_uid] = {
        "userId": new_uid,
        "username": username,
        "passwordHash": generate_password_hash(password),
        "isAdmin": False,
        "token": new_token,
        "avatar": avatar_url
    }
    saveUsers()
    return jsonify({'success': True, 'username': username})

@app.route('/api/admin/delete-user/<target_id>', methods=['DELETE'])
def delete_user(target_id):
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user or not user.get('isAdmin'):
        return jsonify({"error": "Unauthorized"}), 401
        
    if target_id not in users_db:
        return jsonify({"error": "User not found"}), 404
        
    if users_db[target_id].get('isAdmin'):
        return jsonify({"error": "Cannot delete admin user"}), 400
        
    del users_db[target_id]
    saveUsers()
    
    if target_id in userCooldowns:
        del userCooldowns[target_id]
        saveCooldowns()
        
    return jsonify({"success": True})

@app.route('/api/admin/scanner-history', methods=['GET'])
def get_scanner_history():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user or not user.get('isAdmin'):
        return jsonify({"error": "Unauthorized"}), 401
    return jsonify(scanner_history_db)

@app.route('/api/admin/scanner-history', methods=['POST'])
def add_scanner_history():
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user or not user.get('isAdmin'):
        return jsonify({"error": "Unauthorized"}), 401
    
    data = request.json
    uid = data.get('uid')
    if not uid: return jsonify({"error": "Missing uid"}), 400
        
    entry = {
        "id": str(uuid.uuid4()),
        "uid": uid,
        "nickname": data.get('nickname', 'Unknown'),
        "level": data.get('level', 'N/A'),
        "likes": data.get('likes', 'N/A'),
        "region": data.get('region', 'N/A'),
        "timestamp": int(time.time() * 1000)
    }
    
    global scanner_history_db
    scanner_history_db = [e for e in scanner_history_db if e['uid'] != uid]
    scanner_history_db.insert(0, entry)
    saveScannerHistory()
    return jsonify({"success": True, "entry": entry})

@app.route('/api/admin/scanner-history/<entry_id>', methods=['DELETE'])
def delete_scanner_history(entry_id):
    token = request.headers.get('Authorization')
    user = get_user_by_token(token)
    if not user or not user.get('isAdmin'):
        return jsonify({"error": "Unauthorized"}), 401
    
    global scanner_history_db
    if entry_id == "all":
        scanner_history_db = []
    else:
        scanner_history_db = [e for e in scanner_history_db if e['id'] != entry_id]
        
    saveScannerHistory()
    return jsonify({"success": True})

if __name__ == '__main__':
    print(f"TITAN EXE Server (Local Auth) running on port {PORT}")
    app.run(host='0.0.0.0', port=PORT, threaded=True)
